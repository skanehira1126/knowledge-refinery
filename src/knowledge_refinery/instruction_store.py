"""Persist instruction records under a project lock and verify deletions against vault Git."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import subprocess
from typing import Any
from typing import TypeVar

from filelock import SoftFileLock
import yaml

from knowledge_refinery.instruction_schema import Active
from knowledge_refinery.instruction_schema import Retired
from knowledge_refinery.instruction_schema import validate_links
from knowledge_refinery.storage_ops import atomic_write_text
from knowledge_refinery.storage_ops import interprocess_lock
from knowledge_refinery.vault_ops import context_from_vault
from knowledge_refinery.vault_ops import read_vault_id


Document = TypeVar("Document", Active, Retired)


class _Loader(yaml.SafeLoader):
    """Reject duplicate keys rather than silently losing one side of a decision."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        """Construct a unique mapping from node or report the duplicate location."""
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise ValueError(f"Duplicate YAML key near line {node.start_mark.line + 1}")
        return mapping


def digest(value: object) -> str:
    """Identify a JSON-compatible request or snapshot independent of mapping order."""
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _parse(data: str, model: type[Document], project_id: str) -> Document:
    """Validate data as a complete versioned document belonging to project_id."""
    try:
        raw = yaml.load(data, Loader=_Loader)
    except yaml.YAMLError as error:
        raise ValueError(f"Malformed YAML: {error}") from error
    required = {"schema_version", "project_id", "targets"}
    if model is Active:
        required.update(("revision", "policies", "history"))
    if not isinstance(raw, dict) or required - raw.keys():
        raise ValueError("Incomplete instruction document")
    document = model.model_validate(raw)
    if document.project_id != project_id:
        raise ValueError("Wrong instruction project_id")
    return document


def _serialize(document: Document) -> str:
    """Verify the exact YAML to be published, including mutations to nested records."""
    data = yaml.safe_dump(
        document.model_dump(exclude_none=True), allow_unicode=True, sort_keys=False
    )
    if _parse(data, type(document), document.project_id) != document:
        raise ValueError("Instruction serialization changed a record")
    return data


@dataclass
class Snapshot:
    """Hold the two related documents and the validated original-to-summary index."""

    active: Active
    retired: Retired
    redirects: dict[str, str]
    pending: str | None
    original_digest: str

    def check_revision(self, expected: int, *, resuming: str | None = None) -> None:
        """Reject outdated writes and unrelated operations during a pending retirement."""
        if self.pending and self.pending != resuming:
            raise ValueError(f"Resume pending retirement first: {self.pending}")
        if type(expected) is not int or self.active.revision != expected:
            raise ValueError(f"Stale expected_revision, current revision: {self.active.revision}")


@dataclass(frozen=True)
class Recovery:
    """Identify exactly which originals the pinned vault commit can restore."""

    commit: str | None
    missing: dict[str, list[str]]
    approval: dict[str, object] | None = None


class InstructionStore:
    """Manage one registered project without accessing the product repository."""

    def __init__(self, vault: Path, project_id: str) -> None:
        """Resolve vault and project_id before constructing any storage paths."""
        context = context_from_vault(vault, project_id)
        self.vault = context.vault_root
        self.project_id = project_id
        self.directory = context.project_store / "instructions"
        self.current = self.directory / "active.yaml"
        self.archive = self.directory / "retired.yaml"

    def _check_paths(self) -> None:
        """Refuse symlinks, including broken links and non-regular document files."""
        lock = self.directory.with_name(".instructions.lock")
        for path in (
            self.directory.parent.parent,
            self.directory.parent,
            self.directory,
            self.current,
            self.archive,
            lock,
        ):
            if path.is_symlink():
                raise ValueError(f"Instruction symlink: {path.relative_to(self.vault)}")
        for path in (self.current, self.archive):
            if path.exists() and not path.is_file():
                raise ValueError(f"Invalid instruction file: {path.name}")
        if self.directory.exists() and not self.directory.is_dir():
            raise ValueError("Invalid instructions directory")

    def lock(self) -> SoftFileLock:
        """Lock next to the instruction directory, including during initial creation."""
        self._check_paths()
        return interprocess_lock(self.directory)

    def _read(self, path: Path, model: type[Document]) -> Document:
        """Read path as model, distinguishing absence from malformed or unreadable data."""
        try:
            data = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return model(project_id=self.project_id)
        try:
            return _parse(data, model, self.project_id)
        except ValueError as error:
            raise ValueError(f"{path.name}: {error}") from error

    def read(self) -> Snapshot:
        """Read validated records without creating files or opening any registered path."""
        self._check_paths()
        active = self._read(self.current, Active)
        retired = self._read(self.archive, Retired)
        redirects = validate_links(active, retired)
        original_digest = digest(active.model_dump())
        overlap = active.targets.keys() & retired.targets.keys()
        if len(overlap) > 1:
            raise ValueError("Multiple concurrent retirements")
        pending = next(iter(overlap), None)
        for key, old in retired.targets.items():
            if key == pending:
                if (
                    old.previous_revision != active.revision
                    or old.active_digest != original_digest
                ):
                    raise ValueError(
                        f"Conflicting retirement of {key} at revision {active.revision}"
                    )
            elif old.previous_revision >= active.revision:
                raise ValueError(f"Missing active revision for retirement: {key}")
        return Snapshot(active, retired, redirects, pending, original_digest)

    def save(self, state: Snapshot, *, retire: bool = False) -> int:
        """Publish a locked update, verifying any new retirement before dropping originals."""
        self._check_paths()
        state.active.revision += 1
        validate_links(state.active, state.retired)
        if state.active.targets.keys() & state.retired.targets.keys():
            raise ValueError("Unfinished retirement")
        data = _serialize(state.active)
        if retire:
            atomic_write_text(self.archive, _serialize(state.retired))
            self._check_paths()
            if self._read(self.archive, Retired) != state.retired:
                raise ValueError("Retirement verification failed")
        # A manual edit need not honor the MCP lock or increment the revision.
        if digest(self._read(self.current, Active).model_dump()) != state.original_digest:
            raise ValueError(
                "Instruction data changed during update. Inspect the current revision"
            )
        atomic_write_text(self.current, data)
        state.original_digest = digest(state.active.model_dump())
        return state.active.revision

    def _git(self, *args: str) -> str:
        """Read objects from this vault's own Git repository with no inherited worktree."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
        return subprocess.run(
            ["git", "-C", str(self.vault), *args],
            env=env,
            check=True,
            timeout=10,
            capture_output=True,
            encoding="utf-8",
        ).stdout

    def _committed(self) -> tuple[str | None, Active | None]:
        """Read the active document at a pinned vault HEAD, failing closed on uncertainty."""
        try:
            if Path(self._git("rev-parse", "--show-toplevel").strip()).resolve() != self.vault:
                return None, None
            oid = self._git("rev-parse", "--verify", "HEAD^{commit}").strip()
            data = self._git("cat-file", "blob", f"{oid}:{self.current.relative_to(self.vault)}")
            return oid, _parse(data, Active, self.project_id)
        except (OSError, ValueError, subprocess.SubprocessError):
            return None, None

    def recovery(
        self,
        state: Snapshot,
        removed: dict[str, list[str]],
        request: str,
        approval_token: str | None,
    ) -> Recovery:
        """Return the recovery commit or a scoped approval request for missing originals."""
        oid, committed = self._committed()
        missing = {}
        for section, keys in removed.items():
            current = getattr(state.active, section)
            saved = getattr(committed, section) if committed else {}
            differences = [key for key in keys if saved.get(key) != current[key]]
            if differences:
                missing[section] = differences
        token = digest(
            [read_vault_id(self.vault), request, state.active.model_dump(), removed, oid, missing]
        )
        if approval_token is not None and approval_token != token:
            raise ValueError("Stale or mismatched instruction approval")
        if not missing or approval_token is not None:
            return Recovery(oid, missing)
        return Recovery(
            oid,
            missing,
            {
                "status": "approval_required",
                "project_id": self.project_id,
                "revision": state.active.revision,
                "affected": removed,
                "unrecoverable": missing,
                "approval_token": token,
            },
        )


def validate_instructions_at(vault: Path, project_id: str) -> tuple[int, list[dict[str, str]]]:
    """Count existing instruction documents and report structural or interrupted updates."""
    store = InstructionStore(vault, project_id)
    try:
        state = store.read()
        if state.pending:
            raise ValueError(f"Pending retirement: {state.pending}")
    except (OSError, ValueError) as error:
        path = store.directory
        if str(error).startswith(("active.yaml:", "retired.yaml:")):
            path /= str(error).split(":", 1)[0]
        return 0, [{"path": str(path.relative_to(vault)), "error": str(error)}]
    return int(store.current.exists()) + int(store.archive.exists()), []

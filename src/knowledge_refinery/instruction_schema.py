"""Validated instruction records shared by MCP inputs and the two project documents."""

from datetime import datetime
from graphlib import CycleError
from graphlib import TopologicalSorter
from pathlib import PurePosixPath
from pathlib import PureWindowsPath
from typing import Annotated
from typing import Literal

from pydantic import AfterValidator
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


INSTRUCTION_SCHEMA_VERSION = 1


def _relative(path: str) -> str:
    """Return path only for canonical, repository-relative POSIX file names."""
    parsed = PurePosixPath(path)
    if (
        not parsed.parts
        or parsed.is_absolute()
        or ".." in parsed.parts
        or parsed.as_posix() != path
        or PureWindowsPath(path).drive
        or "\\" in path
        or "\x00" in path
    ):
        raise ValueError("Expected a repository-relative file path")
    return path


def _timestamp(value: str) -> str:
    """Return value after checking that its ISO timestamp has a timezone."""
    if datetime.fromisoformat(value).tzinfo is None:
        raise ValueError("Timestamp requires a timezone")
    return value


Id = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", strict=True)]
Text = Annotated[str, Field(pattern=r"\S", strict=True)]
FilePath = Annotated[Text, AfterValidator(_relative)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Commit = Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]
Timestamp = Annotated[str, AfterValidator(_timestamp)]
Revision = Annotated[int, Field(ge=0, strict=True)]
Kind = Literal["plugin", "skill", "guidance", "prompt", "hook", "agent", "other"]


class Record(BaseModel):
    """Reject coercions and unknown fields in input and persisted records."""

    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class TargetRef(Record):
    """Keep target_id, path and optional skill_name together as they were at the time."""

    target_id: Id
    path: FilePath
    skill_name: Text | None = None


class TargetEdit(TargetRef):
    """Describe a file edit, optional metadata, move origin or single-file removal."""

    kind: Kind | None = None
    name: Text | None = None
    parent_id: Id | None = None
    content_hash: Digest | None = None
    previous_path: FilePath | None = None
    removed: bool = False


class Target(Record):
    """Group current paths and observed content hashes under a stable target identity."""

    kind: Kind
    name: Text
    paths: list[FilePath] = Field(min_length=1)
    parent_id: Id | None = None
    hashes: dict[FilePath, Digest] = Field(default_factory=dict)


class Policy(Record):
    """Hold the current confirmed policy text and its originating decision."""

    body: Text
    change_id: Id


class PolicyEdit(Record):
    """Preserve the previous policy, when present, and its replacement."""

    before: Text | None = None
    after: Text


class Decision(Record):
    """Describe a change, its rationale, evidence, evaluation and retention needs."""

    change: Text
    reason: Text
    evidence: list[Text] = Field(default_factory=list)
    expected_behavior: Text | None = None
    result: Text | None = None
    related_changes: list[Id] = Field(default_factory=list)
    protected: bool = False


class RecordRequest(Decision):
    """Bundle the edits and confirmed policy updates made for one decision."""

    targets: list[TargetEdit] = Field(min_length=1)
    policies: dict[Id, Text] = Field(default_factory=dict)


class History(Decision):
    """Keep a decision or summary with its searchable snapshots and original IDs."""

    targets: list[TargetRef] = Field(min_length=1)
    recorded_at: Timestamp
    request_digest: Digest
    policy_changes: dict[Id, PolicyEdit] = Field(default_factory=dict)
    sources: dict[Id, Commit | None] = Field(default_factory=dict)
    period_start: Timestamp | None = None
    period_end: Timestamp | None = None

    @property
    def owners(self) -> set[str]:
        """Return the distinct target IDs sharing this decision."""
        return {ref.target_id for ref in self.targets}

    @property
    def body(self) -> str:
        """Return the human-facing text used for keyword search and size estimates."""
        parts = [self.change, self.reason, self.expected_behavior, self.result, *self.evidence]
        for edit in self.policy_changes.values():
            parts.extend((edit.before, edit.after))
        return "\n".join(part for part in parts if part)


class RetiredTarget(Record):
    """Retain searchable names, the retirement reason and a resumable operation identity."""

    kind: Kind
    name: Text
    paths: list[FilePath] = Field(min_length=1)
    aliases: list[TargetRef] = Field(default_factory=list)
    retired_at: Timestamp
    reason: Text
    replaced_by: Id | None = None
    operation_id: Id
    previous_revision: Revision
    active_digest: Digest
    vault_commit: Commit | None = None


class Active(Record):
    """Represent the current single-revision project state."""

    schema_version: int = Field(
        default=INSTRUCTION_SCHEMA_VERSION,
        ge=INSTRUCTION_SCHEMA_VERSION,
        le=INSTRUCTION_SCHEMA_VERSION,
    )
    project_id: Id
    revision: Revision = 0
    targets: dict[Id, Target] = Field(default_factory=dict)
    policies: dict[Id, Policy] = Field(default_factory=dict)
    history: dict[Id, History] = Field(default_factory=dict)


class Retired(Record):
    """Index retired IDs for this project, including interrupted retirements."""

    schema_version: int = Field(
        default=INSTRUCTION_SCHEMA_VERSION,
        ge=INSTRUCTION_SCHEMA_VERSION,
        le=INSTRUCTION_SCHEMA_VERSION,
    )
    project_id: Id
    targets: dict[Id, RetiredTarget] = Field(default_factory=dict)


def _acyclic(edges: dict[str, set[str]], kind: str) -> None:
    """Reject missing references and cycles in the graph of kind described by edges."""
    if any(not refs <= edges.keys() for refs in edges.values()):
        raise ValueError(f"Unknown {kind} reference")
    try:
        TopologicalSorter(edges).prepare()
    except CycleError as error:
        raise ValueError(f"Cyclic {kind} reference") from error


def _validate_targets(active: Active, retired: Retired) -> None:
    """Validate parent links and successor IDs across both documents."""
    parents = {}
    for key, target in active.targets.items():
        if len(set(target.paths)) != len(target.paths) or target.hashes.keys() - set(target.paths):
            raise ValueError(f"Inconsistent instruction paths: {key}")
        parents[key] = {target.parent_id} if target.parent_id else set()
    _acyclic(parents, "parent")
    successors = {key: set[str]() for key in active.targets}
    for key, old in retired.targets.items():
        if any(ref.target_id != key for ref in old.aliases):
            raise ValueError(f"Invalid retired aliases: {key}")
        successors[key] = {old.replaced_by} if old.replaced_by else set()
    _acyclic(successors, "replacement")


def live_history(active: Active, redirects: dict[str, str]) -> set[str]:
    """Include active decisions and all evidence they still refer to, even after retirement."""
    pending = [
        key for key, event in active.history.items() if event.owners & active.targets.keys()
    ]
    live = set[str]()
    while pending:
        key = pending.pop()
        if key not in live:
            live.add(key)
            pending.extend(redirects.get(ref, ref) for ref in active.history[key].related_changes)
    return live


def _change_links(active: Active, retired: Retired) -> dict[str, str]:
    """Resolve direct and summarized IDs, rejecting dangling or cyclic references."""
    redirects: dict[str, str] = {}
    for cid, event in active.history.items():
        if event.owners - active.targets.keys() - retired.targets.keys():
            raise ValueError(f"Missing instruction target: {cid}")
        if event.policy_changes.keys() - event.owners:
            raise ValueError(f"Policy outside affected targets: {cid}")
        if event.sources and (not event.period_start or not event.period_end):
            raise ValueError(f"Missing summary period: {cid}")
        for original in event.sources:
            if original in active.history or original in redirects:
                raise ValueError(f"Ambiguous instruction change: {original}")
            redirects[original] = cid
    _acyclic(
        {
            cid: {redirects.get(ref, ref) for ref in event.related_changes}
            for cid, event in active.history.items()
        },
        "change",
    )
    if active.history.keys() - live_history(active, redirects):
        raise ValueError("Unreferenced retired instruction history")
    return redirects


def validate_links(active: Active, retired: Retired) -> dict[str, str]:
    """Check references across active and retired and return original-to-summary IDs."""
    _validate_targets(active, retired)
    redirects = _change_links(active, retired)
    operations = [old.operation_id for old in retired.targets.values()]
    if len(set(operations)) != len(operations):
        raise ValueError("Duplicate retirement operation ID")
    for key, policy in active.policies.items():
        source = active.history.get(policy.change_id)
        edit = source.policy_changes.get(key) if source else None
        if key not in active.targets or edit is None or edit.after != policy.body:
            raise ValueError(f"Invalid policy source: {key}")
    return redirects

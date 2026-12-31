"""Serialize knowledge writers and recover interrupted changes to the shared tag tree."""

from collections.abc import Callable
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
from typing import Literal
from typing import TypedDict

from knowledge_refinery.storage_ops import atomic_write_text
from knowledge_refinery.storage_ops import commit_replacement
from knowledge_refinery.storage_ops import interprocess_lock


TAG_TAXONOMY = "knowledge-tags.yaml"
_HISTORY = ".refinery-tag-merge"


class Backup(TypedDict):
    """Keep the original UTF-8 content and a guard against overwriting later edits."""

    path: str
    before: str
    after_hash: str


class Journal(TypedDict):
    """Describe the intended commit. Only a rename from pending to last commits it."""

    operation_id: str
    source_tag: str
    target_tag: str
    vault_id: str
    state: Literal["applied", "undone"]
    changes: list[Backup]
    references_after: str


def digest(text: str) -> str:
    """Return a content fingerprint of the exact UTF-8 text, including line endings."""
    return sha256(text.encode("utf-8")).hexdigest()


def checked_path(vault: Path, relative: str) -> Path:
    """Resolve a journal entry strictly within the vault's knowledge storage.

    Args:
        vault: Canonical vault root.
        relative: Vault-relative taxonomy or knowledge file from a scan or journal.

    Returns:
        Existing regular file without symlinks in its path.
    """
    name = Path(relative)
    parts = name.parts
    document = (
        len(parts) >= 4 and parts[0] == "projects" and parts[2] in {"memory", "experiences"}
    ) or (len(parts) >= 3 and parts[:2] == ("shared", "memory"))
    if relative != TAG_TAXONOMY and (
        not document or name.suffix != ".md" or name.name == "AGENTS.md"
    ):
        raise ValueError("Invalid tag merge destination")
    path = vault / name
    if ".." in parts or path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("Unsafe tag merge destination")
    return path


def _journal_path(vault: Path, pending: bool) -> Path:
    """Return the fixed private journal path for an in-flight or completed operation."""
    root = vault / _HISTORY
    path = root / ("pending.json" if pending else "last.json")
    if root.is_symlink() or path.is_symlink():
        raise ValueError("Tag merge journal must not use symlinks")
    return path


def read_journal(vault: Path, *, pending: bool) -> Journal | None:
    """Load the pending or most recent completed merge, if present in this vault."""
    path = _journal_path(vault, pending)
    if not path.exists():
        return None
    # The vault module initializes the taxonomy, which also uses this lock.
    from knowledge_refinery.vault_ops import read_vault_id

    journal: Journal = json.loads(path.read_text("utf-8"))
    if journal["vault_id"] != read_vault_id(vault):
        raise ValueError("Tag merge journal belongs to another vault")
    return journal


def recover_pending(vault: Path, journal: Journal) -> None:
    """Restore only untouched intermediate revisions, leaving conflicts for manual review.

    Args:
        vault: Locked vault root.
        journal: Uncommitted writes in execution order.

    Returns:
        None after restoring all originals and removing the pending marker.
    """
    restore: list[tuple[Path, str]] = []
    for change in reversed(journal["changes"]):
        path = checked_path(vault, change["path"])
        current = path.read_bytes().decode()
        if current == change["before"]:
            continue
        if digest(current) != change["after_hash"]:
            raise ValueError(f"Tag merge recovery conflict: {change['path']}")
        restore.append((path, change["before"]))
    for path, original in restore:
        atomic_write_text(path, original)
    _journal_path(vault, True).unlink()


@contextmanager
def knowledge_lock(vault: Path, *, recover: bool = True) -> Iterator[Journal | None]:
    """Serialize dictionary and document writes across CLI and MCP processes.

    Args:
        vault: The same root for all knowledge scopes.
        recover: Roll back unfinished writes before continuing. Readers only inspect them.

    Yields:
        The interrupted operation, if one was found.
    """
    root = vault.resolve()
    with interprocess_lock(root / "knowledge-writes"):
        pending = read_journal(root, pending=True)
        if recover and pending:
            recover_pending(root, pending)
        yield pending


def commit_changes(
    vault: Path,
    journal: Journal,
    contents: dict[str, str],
    verify: Callable[[], None],
    before_dictionary: Callable[[], None] | None = None,
) -> None:
    """Apply a locked batch or restore the pending batch on a failed precondition or write.

    Args:
        vault: Canonical vault root under knowledge_lock.
        journal: Ordered originals and expected results.
        contents: Exact replacements keyed by relative path.
        verify: Postconditions checked before committing the journal.
        before_dictionary: When merging, check for residual references before deletion.

    Returns:
        None when all replacements and the commit marker are durable.
    """
    pending = _journal_path(vault, True)
    last = _journal_path(vault, False)
    pending.parent.mkdir(mode=0o700, exist_ok=True)
    ignore = pending.parent / ".gitignore"
    if ignore.is_symlink():
        raise ValueError("Unsafe tag merge journal")
    if not ignore.exists():
        atomic_write_text(ignore, "*\n")
    atomic_write_text(pending, json.dumps(journal, ensure_ascii=False))
    try:
        for change in journal["changes"]:
            relative = change["path"]
            if relative == TAG_TAXONOMY and before_dictionary:
                before_dictionary()
            path = checked_path(vault, relative)
            if path.read_bytes().decode() != change["before"]:
                raise ValueError(f"Tag merge conflict: {relative}")
            atomic_write_text(path, contents[relative])
        verify()
        commit_replacement(pending, last)
    except Exception:
        if pending.exists():
            recover_pending(vault, journal)
        raise

"""Preview and commit reversible leaf-tag merges in an explicitly selected vault."""

from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from datetime import UTC
from datetime import datetime
import json
from pathlib import Path
from typing import Literal

import yaml

from knowledge_refinery.errors import RefineryCliError
from knowledge_refinery.experience_ops import iter_knowledge_paths
from knowledge_refinery.experience_ops import parse_knowledge_document
from knowledge_refinery.front_matter import render_front_matter
from knowledge_refinery.front_matter import split_front_matter
from knowledge_refinery.tag_taxonomy import TagTaxonomy
from knowledge_refinery.tag_taxonomy import validate_tag_taxonomy
from knowledge_refinery.tag_transaction import TAG_TAXONOMY
from knowledge_refinery.tag_transaction import Journal
from knowledge_refinery.tag_transaction import checked_path
from knowledge_refinery.tag_transaction import commit_changes
from knowledge_refinery.tag_transaction import digest
from knowledge_refinery.tag_transaction import knowledge_lock
from knowledge_refinery.tag_transaction import read_journal
from knowledge_refinery.tag_transaction import recover_pending
from knowledge_refinery.vault_ops import VaultContext
from knowledge_refinery.vault_ops import validate_maintenance_context


@dataclass
class _Scan:
    """Hold exact revisions privately and expose only the affected identifiers and tags."""

    originals: dict[str, str]
    changes: dict[str, list[str]] = field(default_factory=dict)
    documents: list[dict[str, object]] = field(default_factory=list)
    archived: list[dict[str, object]] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    target_count: int = 0
    duplicates: int = 0

    def require_safe(self) -> None:
        """Raise on any incomplete scan or invalid assignment, otherwise return None."""
        if self.blockers:
            raise ValueError("Tag merge blocked: " + "、".join(self.blockers))


def _revision(context: VaultContext, source: str, target: str, files: dict[str, str]) -> str:
    """Bind a confirmation to the vault, direction, dictionary and exact reference set."""
    revisions = {path: digest(text) for path, text in files.items()}
    return digest(
        json.dumps(
            [context.vault_path, context.vault_id, source, target, revisions], sort_keys=True
        )
    )


def _taxonomy(scan: _Scan) -> TagTaxonomy:
    """Return the validated current dictionary from the exact bytes used for confirmation."""
    taxonomy = validate_tag_taxonomy(yaml.safe_load(scan.originals[TAG_TAXONOMY]))
    taxonomy.require_current()
    return taxonomy


def _collect(
    scan: _Scan,
    taxonomy: TagTaxonomy,
    source: str,
    target: str,
    relative: str,
    owner: str | None,
    kind: str,
    text: str,
) -> None:
    """Add one record to the scan, retaining archived references separately.

    Args:
        scan: Mutable result for the vault-wide traversal.
        taxonomy: Current definitions used to check the proposed assignment.
        source: Leaf being removed.
        target: Surviving leaf.
        relative: Vault-relative document name.
        owner: Project ID, or None for shared memory.
        kind: Storage collection name.
        text: Original document, including front matter and body.

    Returns:
        None. Invalid documents stop a merge even when their tags are unknown.
    """
    path = Path(relative)
    header, _ = parse_knowledge_document(text, path, kind=kind, project_id=owner)
    tags = header["tags"]
    assert isinstance(tags, list)
    if any(tag.startswith((source + "/", target + "/")) for tag in tags):
        scan.blockers.append("未登録の子タグが記録に残っています")
    if source not in tags and target not in tags:
        return
    scan.originals[relative] = text
    ref: dict[str, object] = {"id": path.stem, "project_id": owner, "kind": kind, "before": tags}
    if header.get("status") == "archived":
        scan.archived.append(ref)
        if source in tags:
            scan.blockers.append("アーカイブ済みの原則が統合元を参照しています")
        return
    if target in tags:
        scan.target_count += 1
    if source not in tags:
        return
    if target in tags:
        after = [tag for tag in tags if tag != source]
        scan.duplicates += 1
    else:
        after = [target if tag == source else tag for tag in tags]
    taxonomy.validate_assignment(tags)
    taxonomy.validate_assignment(after)
    scan.changes[relative] = after
    scan.documents.append({**ref, "after": after, "deduplicated": target in tags})


def _scan(vault: Path, source: str, target: str) -> _Scan:
    """Read all knowledge including archived records, failing closed on unsafe documents."""
    raw = checked_path(vault, TAG_TAXONOMY).read_bytes().decode()
    scan = _Scan({TAG_TAXONOMY: raw})
    taxonomy = _taxonomy(scan)
    seen = set()
    for kind, owner, path in iter_knowledge_paths(vault, project_ids=None, strict=True):
        ident = (kind, owner, path.stem)
        if ident in seen:
            scan.blockers.append(f"文書 ID が重複しています ({owner or 'shared'}/{path.stem})")
        seen.add(ident)
        relative = str(path.relative_to(vault))
        try:
            text = checked_path(vault, relative).read_bytes().decode()
            _collect(scan, taxonomy, source, target, relative, owner, kind, text)
        except (ValueError, OSError, RefineryCliError):
            scan.blockers.append(
                f"記録またはタグを検証できません ({owner or 'shared'}/{path.stem})"
            )
    scan.blockers = list(dict.fromkeys(scan.blockers))
    return scan


def _validate_pair(taxonomy: TagTaxonomy, source: str, target: str) -> None:
    """Reject roots, branches, unknown paths and cross-tree moves before any write."""
    if source == target or source.split("/")[0] != target.split("/")[0]:
        raise ValueError("Choose two different tags in the same tree")
    for tag in (source, target):
        if (
            "/" not in tag
            or tag not in taxonomy.descriptions
            or any(path.startswith(tag + "/") for path in taxonomy.descriptions)
        ):
            raise ValueError("Only registered leaf tags can be merged")


def preview_tag_merge(
    vault: Path, context: VaultContext, source: str, target: str
) -> dict[str, object]:
    """Return the proposed tag arrays and a revision token without changing the vault.

    Args:
        vault: Active vault root.
        context: Verified vault-wide maintenance scope.
        source: Registered leaf to retire.
        target: Registered replacement in the same tree.
    """
    with knowledge_lock(vault, recover=False) as pending:
        validate_maintenance_context(vault, context)
        if pending:
            raise ValueError("Recover the interrupted merge before previewing")
        scan = _scan(vault, source, target)
        taxonomy = _taxonomy(scan)
        _validate_pair(taxonomy, source, target)
        replacements = len(scan.documents) - scan.duplicates
        return {
            "source_tag": source,
            "target_tag": target,
            "taxonomy_updated_at": taxonomy.updated_at,
            "documents": scan.documents,
            "archived": scan.archived,
            "blockers": scan.blockers,
            "affected_count": len(scan.documents),
            "replacement_count": replacements,
            "deduplication_count": scan.duplicates,
            "target_count": scan.target_count,
            "result_count": scan.target_count + replacements,
            "confirmation_id": None
            if scan.blockers
            else _revision(context, source, target, scan.originals),
        }


def _status(journal: Journal | None, *, pending: bool = False) -> dict[str, object]:
    """Return only the operation handle and direction, excluding local backups."""
    if journal is None:
        return {"state": "none"}
    return {
        "state": "interrupted" if pending else journal["state"],
        "source_tag": journal["source_tag"],
        "target_tag": journal["target_tag"],
        "operation_id": journal["operation_id"],
        "affected_count": len(journal["changes"]) - 1,
    }


def tag_merge_status(vault: Path) -> dict[str, object]:
    """Return an interrupted operation in preference to the last committed one."""
    with knowledge_lock(vault, recover=False) as pending:
        return _status(pending or read_journal(vault, pending=False), pending=bool(pending))


def _retag(original: str, tags: list[str], now: str) -> str:
    """Replace only the tag assignment and revision, preserving the exact Markdown suffix."""
    header, _ = split_front_matter(original)
    header.update(tags=tags, updated_at=now)
    lines = original.splitlines(keepends=True)
    end = next(i for i, line in enumerate(lines[1:], 1) if line.rstrip() == "---")
    return render_front_matter(header) + "".join(lines[end + 1 :])


def _dictionary(text: str, now: str, *, remove: str | None = None) -> str:
    """Render a new dictionary revision, preserving additional definition metadata."""
    raw = yaml.safe_load(text)
    if remove:
        del raw["tags"][remove]
    raw["updated_at"] = now
    validate_tag_taxonomy(raw)
    return yaml.safe_dump(raw, allow_unicode=True, sort_keys=False)


def _restore(scan: _Scan, last: Journal, now: str) -> dict[str, str]:
    """Restore the definition first and original tag arrays with fresh write revisions."""
    contents: dict[str, str] = {}
    for change in reversed(last["changes"]):
        key = change["path"]
        if key not in scan.originals or digest(scan.originals[key]) != change["after_hash"]:
            raise ValueError("Tag merge undo conflict")
        if key == TAG_TAXONOMY:
            contents[key] = _dictionary(change["before"], now)
        else:
            before, _ = split_front_matter(change["before"])
            tags = before["tags"]
            assert isinstance(tags, list)
            contents[key] = _retag(scan.originals[key], tags, now)
    return contents


def _commit(
    vault: Path,
    context: VaultContext,
    source: str,
    target: str,
    operation_id: str,
    scan: _Scan,
    contents: dict[str, str],
    state: Literal["applied", "undone"],
    validate: Callable[[], dict[str, object]],
) -> dict[str, object]:
    """Verify the reference set and validation errors before committing a merge or undo.

    Args:
        vault: Locked active vault.
        context: Verified maintenance context.
        source: Original tag.
        target: Replacement tag.
        operation_id: Confirmed preview revision.
        scan: Current reference set under the write lock.
        contents: Replacements in safe execution order.
        state: Requested final state of the operation.
        validate: Full vault validator for the same context.

    Returns:
        Committed operation metadata and validation counts, without document contents.
    """
    expected = _revision(context, source, target, scan.originals | contents)
    journal: Journal = {
        "operation_id": operation_id,
        "state": state,
        "source_tag": source,
        "target_tag": target,
        "vault_id": context.vault_id,
        "references_after": expected,
        "changes": [
            {"path": key, "before": scan.originals[key], "after_hash": digest(text)}
            for key, text in contents.items()
        ],
    }
    baseline = validate()["errors"]
    assert isinstance(baseline, list)
    result = _status(journal)

    def before_dictionary() -> None:
        """Check for new or residual source references before removing the definition."""
        current = _scan(vault, source, target)
        current.require_safe()
        if current.changes:
            raise ValueError("Tag merge conflict: source tag is still referenced")

    def verify() -> None:
        """Reject a partial result, changed reference set or newly introduced error."""
        current = _scan(vault, source, target)
        current.require_safe()
        if _revision(context, source, target, current.originals) != expected:
            raise ValueError("Tag merge conflict: changed documents")
        errors = validate()["errors"]
        assert isinstance(errors, list)
        if any(error not in baseline for error in errors):
            raise ValueError("Tag merge introduced new validation errors")
        result.update(errors_before=len(baseline), errors_after=len(errors))

    commit_changes(
        vault, journal, contents, verify, before_dictionary if state == "applied" else None
    )
    return result


def apply_tag_merge(
    vault: Path,
    context: VaultContext,
    source: str,
    target: str,
    confirmation_id: str,
    validate: Callable[[], dict[str, object]],
) -> dict[str, object]:
    """Apply a matching preview exactly once, retiring the dictionary entry last.

    Args:
        vault: Active vault.
        context: Verified maintenance context.
        source: Confirmed source leaf.
        target: Confirmed destination leaf.
        confirmation_id: Fingerprint returned by the preview.
        validate: Full validator bound to this vault context.

    Returns:
        The committed operation, or its existing receipt on a repeated request.
    """
    with knowledge_lock(vault):
        validate_maintenance_context(vault, context)
        last = read_journal(vault, pending=False)
        scan = _scan(vault, source, target)
        scan.require_safe()
        revision = _revision(context, source, target, scan.originals)
        if last and last["operation_id"] == confirmation_id:
            if last["state"] == "applied" and last["references_after"] == revision:
                return _status(last)
            raise ValueError("Tag merge conflict: previous operation is stale")
        if revision != confirmation_id:
            raise ValueError("Tag merge conflict: preview is stale")
        _validate_pair(_taxonomy(scan), source, target)
        now = datetime.now(UTC).isoformat()
        contents = {
            key: _retag(scan.originals[key], tags, now) for key, tags in scan.changes.items()
        }
        contents[TAG_TAXONOMY] = _dictionary(scan.originals[TAG_TAXONOMY], now, remove=source)
        return _commit(
            vault, context, source, target, confirmation_id, scan, contents, "applied", validate
        )


def undo_tag_merge(
    vault: Path,
    context: VaultContext,
    operation_id: str,
    validate: Callable[[], dict[str, object]],
) -> dict[str, object]:
    """Undo the last unchanged merge or roll back a matching interrupted operation.

    Args:
        vault: Active vault.
        context: Verified maintenance context.
        operation_id: Identifier selected by the user from the operation status.
        validate: Full validator bound to this vault context.

    Returns:
        The undo receipt or interrupted-operation recovery status.
    """
    with knowledge_lock(vault, recover=False) as pending:
        validate_maintenance_context(vault, context)
        last = pending or read_journal(vault, pending=False)
        if not last or operation_id != last["operation_id"]:
            raise ValueError("Unknown tag merge operation")
        if pending:
            recover_pending(vault, pending)
            return {"state": "recovered", "operation_id": operation_id}
        if last["state"] == "undone":
            return _status(last)
        source, target = last["source_tag"], last["target_tag"]
        scan = _scan(vault, source, target)
        scan.require_safe()
        if _revision(context, source, target, scan.originals) != last["references_after"]:
            raise ValueError("Tag merge undo conflict: dictionary or references changed")
        contents = _restore(scan, last, datetime.now(UTC).isoformat())
        return _commit(
            vault, context, source, target, operation_id, scan, contents, "undone", validate
        )

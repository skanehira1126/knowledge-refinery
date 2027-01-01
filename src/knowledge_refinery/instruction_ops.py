"""Record and find project instruction decisions independently from experience and memory."""

from collections.abc import Iterable
from datetime import UTC
from datetime import datetime
from pathlib import PurePosixPath

from pydantic import TypeAdapter

from knowledge_refinery.instruction_schema import Decision
from knowledge_refinery.instruction_schema import FilePath
from knowledge_refinery.instruction_schema import History
from knowledge_refinery.instruction_schema import Id
from knowledge_refinery.instruction_schema import Policy
from knowledge_refinery.instruction_schema import PolicyEdit
from knowledge_refinery.instruction_schema import Record
from knowledge_refinery.instruction_schema import RecordRequest
from knowledge_refinery.instruction_schema import RetiredTarget
from knowledge_refinery.instruction_schema import Target
from knowledge_refinery.instruction_schema import TargetEdit
from knowledge_refinery.instruction_schema import TargetRef
from knowledge_refinery.instruction_schema import Text
from knowledge_refinery.instruction_schema import live_history
from knowledge_refinery.instruction_store import InstructionStore
from knowledge_refinery.instruction_store import Recovery
from knowledge_refinery.instruction_store import Snapshot
from knowledge_refinery.instruction_store import digest


class Selection(Record):
    """Apply all exact filters to one file snapshot, never across sibling targets."""

    target_id: Id | None = None
    file_path: FilePath | None = None
    file_name: Text | None = None
    skill_name: Text | None = None

    def matches(self, ref: TargetRef) -> bool:
        """Return whether ref alone satisfies the supplied conditions."""
        return (
            (self.target_id is None or self.target_id == ref.target_id)
            and (self.skill_name is None or self.skill_name == ref.skill_name)
            and (self.file_path is None or self.file_path == ref.path)
            and (self.file_name is None or self.file_name == PurePosixPath(ref.path).name)
        )


def _now() -> str:
    """Timestamp a decision in UTC."""
    return datetime.now(UTC).isoformat()


def _ref(key: str, target: Target | RetiredTarget, path: str) -> TargetRef:
    """Capture the current skill name, if any, alongside this exact path."""
    return TargetRef(
        target_id=key, path=path, skill_name=target.name if target.kind == "skill" else None
    )


def _unique(refs: Iterable[TargetRef]) -> list[TargetRef]:
    """Preserve the first occurrence of each identity, name and path combination."""
    return list({(ref.target_id, ref.skill_name, ref.path): ref for ref in refs}.values())


def _base(state: Snapshot) -> dict[str, object]:
    """Expose the revision used for the entire response."""
    return {
        "project_id": state.active.project_id,
        "revision": state.active.revision,
        "pending_retirement": state.pending,
    }


def _matches(state: Snapshot, selection: Selection) -> set[str]:
    """Find stable IDs matching current or historical file snapshots."""
    refs = [ref for event in state.active.history.values() for ref in event.targets]
    for key, target in (state.active.targets | state.retired.targets).items():
        refs.extend(_ref(key, target, path) for path in target.paths)
    for retired in state.retired.targets.values():
        refs.extend(retired.aliases)
    return {ref.target_id for ref in refs if selection.matches(ref)}


def list_targets(store: InstructionStore, selection: Selection) -> dict[str, object]:
    """Return searchable current and retired identities, keeping the two states distinct."""
    state = store.read()
    matches = _matches(state, selection)
    targets = [
        {"target_id": key, "status": "active", **item.model_dump(exclude_none=True)}
        for key, item in state.active.targets.items()
        if key in matches and key != state.pending
    ]
    targets.extend(
        {
            "target_id": key,
            "status": "pending" if state.pending == key else "retired",
            **item.model_dump(exclude_none=True, exclude={"active_digest"}),
        }
        for key, item in state.retired.targets.items()
        if key in matches
    )
    return {**_base(state), "targets": targets}


def get_policy(store: InstructionStore, target_id: str) -> dict[str, object]:
    """Return the selected target's policy and ancestors with separate source IDs."""
    state = store.read()
    if target_id not in state.active.targets:
        raise ValueError(f"Unknown active instruction target: {target_id}")
    policies = []
    key: str | None = target_id
    while key:
        if policy := state.active.policies.get(key):
            policies.append({"target_id": key, **policy.model_dump()})
        key = state.active.targets[key].parent_id
    return {**_base(state), "target_id": target_id, "policies": policies}


def _chronological(state: Snapshot) -> list[str]:
    """Sort by timestamp and retain insertion order for equal timestamps."""
    return sorted(
        state.active.history,
        key=lambda cid: datetime.fromisoformat(state.active.history[cid].recorded_at),
    )


def search_history(
    store: InstructionStore, selection: Selection, terms: list[str]
) -> dict[str, object]:
    """Return one preview per matching decision, following skill renames by stable ID."""
    state = store.read()
    matching = _matches(state, selection)
    results = []
    for cid in reversed(_chronological(state)):
        event = state.active.history[cid]
        if not event.owners & matching:
            continue
        if (selection.file_name or selection.file_path) and not any(
            selection.matches(ref) for ref in event.targets
        ):
            continue
        if all(term.casefold() in event.body.casefold() for term in terms):
            results.append(
                {
                    "change_id": cid,
                    "recorded_at": event.recorded_at,
                    "target_ids": sorted(event.owners),
                    "change": event.change,
                    "reason": event.reason,
                    "summary": bool(event.sources),
                }
            )
    return {**_base(state), "history": results}


def get_change(store: InstructionStore, change_id: str) -> dict[str, object]:
    """Resolve a change ID, including IDs folded into an earlier summary."""
    state = store.read()
    cid = state.redirects.get(change_id, change_id)
    if cid not in state.active.history:
        raise ValueError(f"Unknown instruction change: {change_id}")
    event = state.active.history[cid]
    return {
        **_base(state),
        "requested_id": change_id,
        "change_id": cid,
        **event.model_dump(exclude_none=True, exclude={"request_digest"}),
    }


def _edit_targets(state: Snapshot, edits: list[TargetEdit]) -> list[TargetRef]:
    """Apply all file edits of each target against the same pre-change identity."""
    groups: dict[str, list[TargetEdit]] = {}
    for edit in edits:
        groups.setdefault(edit.target_id, []).append(edit)
    return _unique(ref for group in groups.values() for ref in _edit_target(state, group))


def _edit_target(state: Snapshot, edits: list[TargetEdit]) -> list[TargetRef]:
    """Group one target's old and new paths before taking searchable snapshots."""
    key = edits[0].target_id
    if key in state.retired.targets:
        raise ValueError(f"Retired instruction ID cannot be reused: {key}")
    original = state.active.targets.get(key)
    kinds = {e.kind for e in edits if e.kind}
    names = {value for e in edits for value in (e.name, e.skill_name) if value}
    parents = {e.parent_id for e in edits if "parent_id" in e.model_fields_set}
    if original:
        kinds.add(original.kind)
    if len(kinds) > 1 or len(names) > 1 or len(parents) > 1:
        raise ValueError(f"Conflicting target metadata: {key}")
    skill = any(e.skill_name for e in edits)
    kind = next(iter(kinds), "skill" if skill else "guidance")
    if (skill and kind != "skill") or (kind == "skill" and not original and not skill):
        raise ValueError("A new skill requires matching kind and skill_name")
    paths, hashes, refs = _edit_paths(original, edits)
    if not paths:
        raise ValueError("Removing the final path requires explicit retirement")
    target = Target(
        kind=kind,
        name=next(iter(names), original.name if original else paths[0]),
        parent_id=next(iter(parents), original.parent_id if original else None),
        paths=paths,
        hashes=hashes,
    )
    if original and target.name != original.name:
        refs.extend(_ref(key, original, path) for path in original.paths)
        refs.extend(_ref(key, target, path) for path in paths)
    else:
        refs.extend(_ref(key, target, e.path) for e in edits if not e.removed)
    state.active.targets[key] = target
    return refs


def _edit_paths(
    original: Target | None, edits: list[TargetEdit]
) -> tuple[list[str], dict[str, str], list[TargetRef]]:
    """Verify moves and removals, preserving unchanged paths and their observed hashes."""
    paths = list(original.paths) if original else []
    hashes = dict(original.hashes) if original else {}
    refs = []
    seen: set[str] = set()
    for edit in edits:
        previous = edit.previous_path or edit.path
        if seen.intersection((previous, edit.path)):
            raise ValueError("Multiple edits for one instruction path")
        seen.update((previous, edit.path))
        if original and previous in original.paths:
            refs.append(_ref(edit.target_id, original, previous))
            hashes.pop(previous, None)
        if edit.removed:
            if edit.previous_path or edit.content_hash or previous not in paths:
                raise ValueError("Invalid instruction file removal")
            paths.remove(previous)
        elif edit.previous_path:
            if previous not in paths or edit.path in paths:
                raise ValueError("Unknown move source or occupied destination")
            paths[paths.index(previous)] = edit.path
        elif edit.path not in paths:
            paths.append(edit.path)
        if edit.content_hash:
            hashes[edit.path] = edit.content_hash
    return paths, hashes, refs


def _retry(state: Snapshot, cid: str, request: str) -> bool:
    """Accept only an identical request for an existing ID, never reuse summarized IDs."""
    TypeAdapter(Id).validate_python(cid)
    if cid in state.redirects:
        raise ValueError(f"Change already summarized by {state.redirects[cid]}")
    existing = state.active.history.get(cid)
    if existing and existing.request_digest != request:
        raise ValueError(f"Conflicting instruction change ID: {cid}")
    return existing is not None


def record_change(
    store: InstructionStore, change_id: str, expected_revision: int, decision: RecordRequest
) -> dict[str, object]:
    """Commit target registration, policy updates and their common rationale together."""
    owners = {edit.target_id for edit in decision.targets}
    if decision.policies.keys() - owners:
        raise ValueError("Policy updates must refer to affected targets")
    request = digest(
        [
            "record",
            decision.model_dump(),
            ["parent_id" in edit.model_fields_set for edit in decision.targets],
        ]
    )
    with store.lock():
        state = store.read()
        if not _retry(state, change_id, request):
            state.check_revision(expected_revision)
            refs = _edit_targets(state, decision.targets)
            event = History(
                **decision.model_dump(include=set(Decision.model_fields)),
                recorded_at=_now(),
                targets=refs,
                request_digest=request,
            )
            for key, body in decision.policies.items():
                old = state.active.policies.get(key)
                if old is None or old.body != body:
                    event.policy_changes[key] = PolicyEdit(
                        before=old.body if old else None, after=body
                    )
                    state.active.policies[key] = Policy(body=body, change_id=change_id)
            state.active.history[change_id] = event
            store.save(state)
        return {**_base(state), "change_id": change_id, "target_ids": sorted(owners)}


REVIEW_COUNT = 20
REVIEW_CHARS = 20_000
KEEP_RECENT = 5


def _candidates(state: Snapshot, target_id: str, ids: list[str]) -> tuple[int, int, list[str]]:
    """Count unsummarized decisions and return only IDs safe for semantic review."""
    history = state.active.history
    originals = [cid for cid in ids if not history[cid].sources]
    size = sum(len(history[cid].body) for cid in originals)
    candidates = []
    if len(originals) >= REVIEW_COUNT or size >= REVIEW_CHARS:
        keep = set(originals[-KEEP_RECENT:])
        keep.update(policy.change_id for policy in state.active.policies.values())
        keep.update(
            state.redirects.get(ref, ref)
            for item in history.values()
            for ref in item.related_changes
        )
        candidates = [
            cid
            for cid in ids
            if cid not in keep
            and not history[cid].protected
            and history[cid].owners == {target_id}
        ]
    return len(originals), size, candidates


def review(store: InstructionStore) -> dict[str, object]:
    """Inventory stored records only. Report invalid data without returning writable candidates."""
    try:
        state = store.read()
    except (OSError, ValueError) as error:
        return {"project_id": store.project_id, "errors": [str(error)], "targets": []}
    groups: dict[str, list[str]] = {key: [] for key in state.active.targets}
    for cid in _chronological(state):
        for key in state.active.history[cid].owners & groups.keys():
            groups[key].append(cid)
    results = []
    for key, ids in groups.items():
        count, size, candidates = _candidates(state, key, ids)
        results.append(
            {
                "target_id": key,
                "count": count,
                "characters": size,
                "candidate_ids": [] if state.pending else candidates,
            }
        )
    return {
        **_base(state),
        "targets": results,
        "retired_count": len(state.retired.targets),
        "errors": [f"Pending retirement: {state.pending}"] if state.pending else [],
    }


def _summary(
    events: dict[str, History], summary: str, request: str, recovery: Recovery
) -> History:
    """Flatten prior source maps and retain the period, aliases and outbound references."""
    sources: dict[str, str | None] = {}
    for cid, item in events.items():
        sources.update(item.sources)
        sources[cid] = None if cid in recovery.missing.get("history", []) else recovery.commit
    entries = list(events.values())
    return History(
        change=f"履歴{len(events)}件を統合",
        reason=summary,
        recorded_at=_now(),
        sources=sources,
        request_digest=request,
        period_start=min(
            (e.period_start or e.recorded_at for e in entries), key=datetime.fromisoformat
        ),
        period_end=max(
            (e.period_end or e.recorded_at for e in entries), key=datetime.fromisoformat
        ),
        targets=_unique(ref for e in entries for ref in e.targets),
        related_changes=sorted({ref for e in entries for ref in e.related_changes}),
        evidence=list(dict.fromkeys(ref for e in entries for ref in e.evidence)),
    )


def compact(
    store: InstructionStore,
    target_id: str,
    change_ids: list[str],
    summary_id: str,
    summary: str,
    expected_revision: int,
    approval_token: str | None = None,
) -> dict[str, object]:
    """Replace approved candidates by one verified summary in the same atomic revision."""
    if len(change_ids) < 2 or len(change_ids) != len(set(change_ids)) or not summary.strip():
        raise ValueError("Specify a summary and at least two distinct change IDs")
    selected = sorted(change_ids)
    request = digest(["compact", target_id, selected, summary_id, summary])
    with store.lock():
        state = store.read()
        if not _retry(state, summary_id, request):
            state.check_revision(expected_revision)
            ids = [
                cid
                for cid in _chronological(state)
                if target_id in state.active.history[cid].owners
            ]
            _, _, candidates = _candidates(state, target_id, ids)
            if target_id not in state.active.targets or set(selected) - set(candidates):
                raise ValueError("Only current compaction candidates of this target may be merged")
            recovery = store.recovery(state, {"history": selected}, request, approval_token)
            if recovery.approval:
                return recovery.approval
            events = {cid: state.active.history.pop(cid) for cid in candidates if cid in selected}
            state.active.history[summary_id] = _summary(events, summary, request, recovery)
            store.save(state)
        return {
            **_base(state),
            "status": "compacted",
            "change_id": summary_id,
            "target_id": target_id,
            "source_ids": selected,
        }


def _retirement_scope(state: Snapshot, target_id: str) -> tuple[dict[str, list[str]], list[str]]:
    """Keep shared decisions and all references reachable from remaining targets."""
    active = state.active
    if target_id not in active.targets:
        raise ValueError(f"Unknown instruction target: {target_id}")
    children = [key for key, target in active.targets.items() if target.parent_id == target_id]
    if children:
        raise ValueError(f"Reassign dependent instruction targets first: {children}")
    remaining = active.model_copy(update={"targets": dict(active.targets)})
    del remaining.targets[target_id]
    live = live_history(remaining, state.redirects)
    kept = sorted(cid for cid in live if target_id in active.history[cid].owners)
    return {
        "targets": [target_id],
        "policies": [target_id] if target_id in active.policies else [],
        "history": sorted(active.history.keys() - live),
    }, kept


def retire(
    store: InstructionStore,
    target_id: str,
    reason: str,
    operation_id: str,
    expected_revision: int,
    replaced_by: str | None = None,
    approval_token: str | None = None,
) -> dict[str, object]:
    """Record a confirmed retirement first, then remove only recoverable or approved data."""
    request = digest(["retire", target_id, reason, operation_id, replaced_by])
    with store.lock():
        state = store.read()
        old = state.retired.targets.get(target_id)
        if old:
            if (old.operation_id, old.reason, old.replaced_by) != (
                operation_id,
                reason,
                replaced_by,
            ):
                raise ValueError("Conflicting retirement request")
            if state.pending != target_id:
                return {
                    **_base(state),
                    "status": "retired",
                    "target_id": target_id,
                    "operation_id": operation_id,
                    "vault_commit": old.vault_commit,
                }
        state.check_revision(expected_revision, resuming=target_id)
        active = state.active
        if replaced_by and (replaced_by == target_id or replaced_by not in active.targets):
            raise ValueError("Choose an active replacement other than the retiring target")
        removed, kept = _retirement_scope(state, target_id)
        target = active.targets[target_id]
        entry = old or RetiredTarget(
            name=target.name,
            kind=target.kind,
            paths=target.paths,
            aliases=_unique(
                ref
                for item in active.history.values()
                for ref in item.targets
                if ref.target_id == target_id
            ),
            retired_at=_now(),
            reason=reason,
            operation_id=operation_id,
            replaced_by=replaced_by,
            previous_revision=active.revision,
            active_digest=state.original_digest,
        )
        recovery = store.recovery(state, removed, request, approval_token)
        if recovery.approval:
            return {**recovery.approval, "kept_history": kept}
        entry.vault_commit = None if recovery.missing else recovery.commit
        state.retired.targets[target_id] = entry
        del active.targets[target_id]
        active.policies.pop(target_id, None)
        for cid in removed["history"]:
            del active.history[cid]
        store.save(state, retire=True)
        state.pending = None
        return {
            **_base(state),
            "status": "retired",
            "target_id": target_id,
            "operation_id": operation_id,
            "vault_commit": entry.vault_commit,
            "kept_history": kept,
            "removed": removed,
        }

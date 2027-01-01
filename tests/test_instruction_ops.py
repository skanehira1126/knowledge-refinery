"""Check project-scoped instruction decisions, preservation and Git recovery."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
from typing import Any
from typing import cast

import pytest
import yaml

from knowledge_refinery import instruction_ops as ops
from knowledge_refinery import instruction_store
from knowledge_refinery.instruction_schema import RecordRequest
from knowledge_refinery.instruction_schema import TargetEdit
from knowledge_refinery.instruction_store import InstructionStore
from knowledge_refinery.vault_ops import init_vault
from knowledge_refinery.vault_ops import setup_project


@pytest.fixture
def store(tmp_path: Path) -> InstructionStore:
    """Create an isolated project with no instruction directory or Git repository."""
    project = tmp_path / "repo"
    project.mkdir()
    vault = tmp_path / "vault"
    init_vault(vault)
    setup_project(project, vault, project_id="sample")
    return InstructionStore(vault, "sample")


def _skill(name: str) -> TargetEdit:
    """Construct a skill whose initial name matches its stable ID."""
    return TargetEdit(target_id=name, path=f"skills/{name}/SKILL.md", skill_name=name)


def _decision(*targets: TargetEdit, **fields: Any) -> RecordRequest:
    """Supply a test rationale with optional policy and evidence fields."""
    return RecordRequest(
        targets=list(targets) or [_skill("review")], change="確認", reason="根拠", **fields
    )


def _git(store: InstructionStore, *args: str) -> str:
    """Run Git only within the fixture vault, without hooks or signing."""
    return subprocess.run(
        [
            "git",
            "-C",
            str(store.vault),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "commit.gpgSign=false",
            *args,
        ],
        capture_output=True,
        check=True,
        text=True,
    ).stdout.strip()


def _commit(store: InstructionStore) -> str:
    """Commit the current instruction originals and return their exact revision."""
    _git(store, "init", "-q")
    _git(store, "add", str(store.current))
    _git(store, "commit", "-qm", "checkpoint")
    return _git(store, "rev-parse", "HEAD")


def test_one_decision_per_change(store: InstructionStore) -> None:
    """Avoid creating empty files and avoid matching filters across two different skills."""
    selection = ops.Selection(file_name="SKILL.md")
    assert ops.list_targets(store, selection)["targets"] == []
    assert ops.review(store)["revision"] == 0
    assert not store.directory.exists()
    request = _decision(_skill("review"), _skill("publish"), policies={"review": "承認必須"})
    saved = ops.record_change(store, "approve", 0, request)
    assert saved == ops.record_change(store, "approve", 0, request)
    assert saved["revision"] == 1
    assert not store.archive.exists()
    assert len(store.read().active.targets) == 2
    hits = ops.search_history(store, selection, ["確認", "根拠"])["history"]
    assert [row["change_id"] for row in cast(list[dict[str, Any]], hits)] == ["approve"]
    for name in ("review", "publish"):
        assert ops.search_history(store, ops.Selection(skill_name=name), [])["history"] == hits
    impossible = ops.Selection(skill_name="review", file_path="skills/publish/SKILL.md")
    assert not ops.list_targets(store, impossible)["targets"]
    assert not ops.search_history(store, impossible, [])["history"]
    with pytest.raises(ValueError, match="Conflicting"):
        ops.record_change(store, "approve", 1, _decision())
    with pytest.raises(ValueError, match="Stale"):
        ops.record_change(store, "different", 0, request)
    assert list(store.read().active.history) == ["approve"]


def test_policy_lineage_and_renames(store: InstructionStore) -> None:
    """Preserve parent policy provenance, historical name/path pairs and unrelated files."""
    parent = TargetEdit(target_id="common", path="AGENTS.md")
    child = _skill("review").model_copy(update={"parent_id": "common"})
    aux = TargetEdit(target_id="review", path="rules.md", content_hash="b" * 64)
    ops.record_change(
        store,
        "start",
        0,
        _decision(parent, child, aux, policies={"common": "共通", "review": "旧"}),
    )
    move = TargetEdit(
        target_id="review",
        skill_name="audit",
        path="skills/audit/SKILL.md",
        previous_path=child.path,
        content_hash="a" * 64,
    )
    ops.record_change(store, "move", 1, _decision(move, policies={"review": "新"}))
    assert ops.get_policy(store, "review")["policies"] == [
        {"target_id": "review", "body": "新", "change_id": "move"},
        {"target_id": "common", "body": "共通", "change_id": "start"},
    ]
    assert ops.get_change(store, "move")["policy_changes"] == {
        "review": {"before": "旧", "after": "新"}
    }
    assert store.read().active.targets["review"].hashes == {
        "rules.md": "b" * 64,
        move.path: "a" * 64,
    }
    for name in ("audit", "review"):
        results = ops.search_history(store, ops.Selection(skill_name=name), [])["history"]
        assert len(cast(list[object], results)) == 2
    assert not ops.list_targets(store, ops.Selection(skill_name="review", file_path=move.path))[
        "targets"
    ]
    with pytest.raises(ValueError, match="dependent"):
        ops.retire(store, "common", "removed", "end", 2)
    with pytest.raises(ValueError, match="Cyclic"):
        ops.record_change(
            store, "cycle", 2, _decision(parent.model_copy(update={"parent_id": "review"}))
        )
    with pytest.raises(ValueError, match="Unknown change"):
        ops.record_change(store, "missing", 2, _decision(related_changes=["missing-other"]))
    assert store.read().active.revision == 2


def test_competing_writers(store: InstructionStore) -> None:
    """Only one independent writer can commit against a given revision."""

    def write(cid: str) -> str:
        """Race one decision against the other first writer."""
        try:
            ops.record_change(store, cid, 0, _decision())
        except ValueError as error:
            assert "Stale" in str(error)
            return ""
        return cid

    with ThreadPoolExecutor(max_workers=2) as executor:
        winners = set(executor.map(write, ("one", "two"))) - {""}
    assert len(winners) == 1 and set(store.read().active.history) == winners


@pytest.mark.parametrize(
    "path", ["/AGENTS.md", "../AGENTS.md", "p/../a", "a//b", "C:/bad", r"a\b", "."]
)
def test_invalid_paths(path: str) -> None:
    """Reject absolute paths, traversal and ambiguous platform path representations."""
    with pytest.raises(ValueError):
        TargetEdit(target_id="test", path=path)


@pytest.mark.parametrize("link", ["instructions", "active.yaml", "retired.yaml"])
def test_symlinks(store: InstructionStore, link: str, tmp_path: Path) -> None:
    """Even a dangling symlink must not turn into a write target."""
    outside = tmp_path / "external"
    path = store.directory if link == "instructions" else store.directory / link
    path.parent.mkdir(exist_ok=True)
    path.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        ops.record_change(store, "new", 0, _decision())
    assert path.is_symlink() and not outside.exists()


@pytest.mark.parametrize("bad", ["{}", "bad: [", "schema_version: 1\nschema_version: 2", ""])
def test_invalid_documents_fail_closed(store: InstructionStore, bad: str) -> None:
    """Keep invalid input untouched and provide the file name to the audit."""
    store.directory.mkdir()
    store.current.write_text(bad)
    assert "active.yaml" in str(ops.review(store)["errors"])
    with pytest.raises(ValueError):
        ops.record_change(store, "new", 0, _decision())
    assert store.current.read_text() == bad


def test_retirement_preserves_live_references_and_unrelated_edits(store: InstructionStore) -> None:
    """Retain shared and referenced decisions while pruning only Git-backed originals."""
    ops.record_change(store, "only", 0, _decision(policies={"review": "確認必須"}))
    ops.record_change(store, "linked", 1, _decision())
    ops.record_change(store, "shared", 2, _decision(_skill("review"), _skill("publish")))
    oid = _commit(store)
    ops.record_change(
        store, "uncommitted", 3, _decision(_skill("publish"), related_changes=["linked"])
    )
    result = ops.retire(store, "review", "統合", "retire", 4, replaced_by="publish")
    assert result["vault_commit"] == oid
    assert result["kept_history"] == ["linked", "shared"]
    assert ops.retire(store, "review", "統合", "retire", 4, "publish")["revision"] == 5
    active = store.read().active
    assert set(active.history) == {"shared", "linked", "uncommitted"}
    assert set(active.targets) == {"publish"} and not active.policies
    original = yaml.safe_load(
        _git(store, "show", f"{oid}:{store.current.relative_to(store.vault)}")
    )
    assert original["history"]["only"]["policy_changes"]["review"]["after"] == "確認必須"
    assert "確認必須" not in store.archive.read_text()
    with pytest.raises(ValueError, match="Retired"):
        ops.record_change(store, "reuse", 5, _decision())
    same_name = _skill("review").model_copy(update={"target_id": "new-review"})
    ops.record_change(store, "different", 5, _decision(same_name))
    assert ops.get_policy(store, "new-review")["policies"] == []


@pytest.mark.parametrize("git", ["absent", "unborn", "staged"])
def test_unrecoverable_deletion_is_bound_to_approval(store: InstructionStore, git: str) -> None:
    """Never treat a staged update or an untracked record as a restorable original."""
    ops.record_change(store, "start", 0, _decision())
    if git == "staged":
        _commit(store)
    elif git == "unborn":
        _git(store, "init", "-q")
    ops.record_change(store, "next", 1, _decision())
    if git == "staged":
        _git(store, "add", str(store.current))
    before = store.current.read_bytes()
    result = ops.retire(store, "review", "理由", "stop", 2)
    assert result["status"] == "approval_required" and "next" in str(result["unrecoverable"])
    assert before == store.current.read_bytes() and not store.archive.exists()
    token = str(result["approval_token"])
    with pytest.raises(ValueError, match="approval"):
        ops.retire(store, "review", "別理由", "stop", 2, approval_token=token)
    assert (
        ops.retire(store, "review", "理由", "stop", 2, approval_token=token)["status"] == "retired"
    )
    assert store.read().retired.targets["review"].vault_commit is None


def test_resume_interrupted_retirement(
    store: InstructionStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed second replace leaves a detectable, resumable operation and blocks other writes."""
    ops.record_change(store, "start", 0, _decision())
    _commit(store)
    write = instruction_store.atomic_write_text

    def stop_after_archive(path: Path, content: str) -> None:
        """Simulate loss of the writer after publishing the retirement record."""
        if path == store.current:
            raise OSError("interruption")
        write(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(instruction_store, "atomic_write_text", stop_after_archive)
        with pytest.raises(OSError, match="interruption"):
            ops.retire(store, "review", "終了", "stop", 1)
    assert ops.review(store)["pending_retirement"] == "review"
    with pytest.raises(ValueError, match="pending"):
        ops.record_change(store, "other", 1, _decision())
    with pytest.raises(ValueError, match="Conflicting"):
        ops.retire(store, "review", "終了", "different", 1)
    first = store.archive.read_bytes()
    assert ops.retire(store, "review", "終了", "stop", 1)["revision"] == 2
    assert first == store.archive.read_bytes() and not store.read().active.targets


def _inventory(store: InstructionStore) -> dict[str, Any]:
    """Return review statistics for the primary target."""
    rows = cast(list[dict[str, Any]], ops.review(store)["targets"])
    return next(row for row in rows if row["target_id"] == "review")


def _series(store: InstructionStore) -> None:
    """Create 19 decisions with protected, referenced, shared and current policy sources."""
    for i in range(19):
        targets = [_skill("review")]
        if i == 3:
            targets.append(_skill("publish"))
        request = _decision(
            *targets,
            protected=i == 0,
            policies={"review": "制約"} if i == 1 else {},
            related_changes=["c2"] if i == 4 else [],
        )
        ops.record_change(store, f"c{i}", i, request)


def test_review_length_threshold_and_compaction_approval(store: InstructionStore) -> None:
    """Use the inclusive text threshold even when fewer than 20 items exist."""
    _series(store)
    assert _inventory(store)["candidate_ids"] == []
    active = store.read()
    # One long observation makes the combined body exactly 19,999 characters.
    active.active.history["c0"].result = "あ" * (19_998 - _inventory(store)["characters"])
    store.save(active)
    assert _inventory(store)["characters"] == 19_999 and not _inventory(store)["candidate_ids"]
    active.active.history["c0"].result += "い"
    store.save(active)
    assert _inventory(store)["characters"] == 20_000
    assert _inventory(store)["candidate_ids"] == [f"c{i}" for i in range(4, 14)]
    before = store.current.read_bytes()
    selected = ["c4", "c5"]
    preview = ops.compact(store, "review", selected, "summary", "理由と例外", 21)
    assert preview["unrecoverable"] == {"history": selected}
    assert before == store.current.read_bytes()
    token = str(preview["approval_token"])
    with pytest.raises(ValueError, match="approval"):
        ops.compact(store, "review", selected, "summary", "違う要約", 21, token)
    ops.compact(store, "review", selected, "summary", "理由と例外", 21, token)
    assert ops.get_change(store, "c4")["sources"] == {"c4": None, "c5": None}


def test_compaction_recovery_and_recompaction(
    store: InstructionStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep original IDs, timestamps and recovery points through multiple summaries."""
    _series(store)
    assert _inventory(store)["count"] == 19 and not _inventory(store)["candidate_ids"]
    ops.record_change(store, "c19", 19, _decision())
    assert _inventory(store)["candidate_ids"] == [f"c{i}" for i in range(4, 15)]
    for protected in ("c0", "c1", "c2", "c3", "c15", "c19"):
        with pytest.raises(ValueError, match="candidates"):
            ops.compact(store, "review", [protected, "c5"], "summary", "根拠", 20)
    oid = _commit(store)
    before = store.current.read_bytes()
    first = ops.get_change(store, "c4")["recorded_at"]

    def fail(path: Path, data: str) -> None:
        """Refuse to publish the summary before replacing originals."""
        raise OSError("disk full")

    selected = ["c4", "c5"]
    with monkeypatch.context() as patch:
        patch.setattr(instruction_store, "atomic_write_text", fail)
        with pytest.raises(OSError, match="disk full"):
            ops.compact(store, "review", selected, "summary", "判断と例外", 20)
    assert store.current.read_bytes() == before
    saved = ops.compact(store, "review", selected, "summary", "判断と例外", 20)
    assert ops.compact(store, "review", selected, "summary", "判断と例外", 20) == saved
    assert ops.get_change(store, "c4")["change_id"] == "summary"
    assert _inventory(store)["count"] == 18 and not _inventory(store)["candidate_ids"]
    for revision in (21, 22):
        ops.record_change(store, f"next-{revision}", revision, _decision())
    second = _commit(store)
    ops.compact(store, "review", ["summary", "c6"], "latest", "例外を維持", 23)
    detail = ops.get_change(store, "c4")
    assert detail["sources"] == {"c4": oid, "c5": oid, "summary": second, "c6": second}
    assert detail["change_id"] == "latest" and detail["period_start"] == first
    assert detail["related_changes"] == ["c2"]
    assert ops.get_change(store, "summary")["change_id"] == "latest"
    with pytest.raises(ValueError, match="summarized"):
        ops.record_change(store, "c5", 24, _decision())


def test_inventory_compares_only_local_paths(tmp_path: Path, store: InstructionStore) -> None:
    """Exercise the distributed scanner with a move, external edit, absent baseline and link."""
    import hashlib
    import json
    import sys

    root = tmp_path / "repo"
    original = hashlib.sha256(b"before").hexdigest()
    for name in ("AGENTS.md", "CLAUDE.md", "prompt.md"):
        (root / name).write_text("before")
    request = _decision(
        TargetEdit(target_id="agents", path="AGENTS.md", content_hash=original),
        TargetEdit(target_id="moved", path="missing.md", content_hash=original),
        TargetEdit(target_id="extra", path="prompt.md"),
        TargetEdit(target_id="failed", path="folder"),
    )
    ops.record_change(store, "start", 0, request)
    (root / "folder").mkdir()
    (root / "folder/SKILL.md").symlink_to(store.current)
    (root / "AGENTS.md").write_text("external edit")
    listing = ops.list_targets(store, ops.Selection())
    scanner = Path(__file__).resolve().parents[1] / "skills/refinery-instructions/scripts/scan.py"
    result = subprocess.run(
        [sys.executable, str(scanner), str(root)],
        check=True,
        input=json.dumps(listing),
        capture_output=True,
        text=True,
    )
    files = {row["path"]: row for row in json.loads(result.stdout)["files"]}
    assert {path: row["status"] for path, row in files.items()} == {
        "AGENTS.md": "changed",
        "missing.md": "missing",
        "CLAUDE.md": "new",
        "prompt.md": "initial",
        "folder/SKILL.md": "symlink",
        "folder": "unreadable",
    }
    assert files["CLAUDE.md"]["possible_moves_from"] == ["missing.md"]
    assert "external edit" not in result.stdout
    assert store.read().active.revision == 1


def test_rename_whole_skill_without_crossing_snapshots(store: InstructionStore) -> None:
    """Multiple moves in one change must only match combinations that actually existed."""
    original = [_skill("review"), TargetEdit(target_id="review", path="skills/review/ref.md")]
    ops.record_change(store, "start", 0, _decision(*original))
    moves = [
        TargetEdit(
            target_id="review",
            skill_name="audit",
            previous_path=e.path,
            path=e.path.replace("review", "audit"),
        )
        for e in original
    ]
    ops.record_change(store, "rename", 1, _decision(*moves))
    for skill, path in (("audit", original[1].path), ("review", moves[1].path)):
        selection = ops.Selection(skill_name=skill, file_path=path)
        assert not ops.list_targets(store, selection)["targets"]
        assert not ops.search_history(store, selection, [])["history"]
    remove = TargetEdit(target_id="review", path=moves[1].path, removed=True)
    ops.record_change(store, "drop-ref", 2, _decision(remove))
    assert store.read().active.targets["review"].paths == [moves[0].path]
    with pytest.raises(ValueError, match="retirement"):
        ops.record_change(
            store, "last", 3, _decision(remove.model_copy(update={"path": moves[0].path}))
        )


def test_approval_cannot_cover_later_edits_or_invalid_links(store: InstructionStore) -> None:
    """Check content as well as revision and never normalize damaged references on write."""
    ops.record_change(store, "start", 0, _decision())
    preview = ops.retire(store, "review", "終了", "op", 1)
    data = yaml.safe_load(store.current.read_text())
    data["history"]["start"]["change"] = "manual edit"
    store.current.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="approval"):
        ops.retire(store, "review", "終了", "op", 1, approval_token=str(preview["approval_token"]))
    assert not store.archive.exists()
    data["history"]["start"]["related_changes"] = ["start"]
    store.current.write_text(yaml.safe_dump(data))
    assert "Cyclic" in str(ops.review(store)["errors"])
    with pytest.raises(ValueError, match="Cyclic"):
        ops.record_change(store, "other", 1, _decision())


def test_same_revision_manual_edit_during_retirement(
    store: InstructionStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Leave conflicting active data untouched if it changed after recording retirement."""
    ops.record_change(store, "start", 0, _decision())
    _commit(store)
    write = instruction_store.atomic_write_text

    def external_edit(path: Path, content: str) -> None:
        """Simulate an external editor ignoring the MCP project lock."""
        write(path, content)
        if path == store.archive:
            store.current.write_text(store.current.read_text().replace("根拠", "別の根拠"))

    monkeypatch.setattr(instruction_store, "atomic_write_text", external_edit)
    with pytest.raises(ValueError, match="changed during"):
        ops.retire(store, "review", "終了", "op", 1)
    assert "別の根拠" in store.current.read_text()
    with pytest.raises(ValueError, match="Conflicting retirement"):
        ops.retire(store, "review", "終了", "op", 1)


def test_partial_recovery_retains_per_source_commit(store: InstructionStore) -> None:
    """An approved missing original must not lose another source's valid recovery point."""
    _series(store)
    ops.record_change(store, "c19", 19, _decision())
    oid = _commit(store)
    data = yaml.safe_load(store.current.read_text())
    data["history"]["c5"]["reason"] = "uncommitted"
    store.current.write_text(yaml.safe_dump(data))
    preview = ops.compact(store, "review", ["c4", "c5"], "summary", "要約", 20)
    assert preview["unrecoverable"] == {"history": ["c5"]}
    ops.compact(
        store, "review", ["c4", "c5"], "summary", "要約", 20, str(preview["approval_token"])
    )
    assert ops.get_change(store, "c4")["sources"] == {"c4": oid, "c5": None}

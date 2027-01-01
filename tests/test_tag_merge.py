from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
from typing import Any

import pytest

from knowledge_refinery import tag_transaction
from knowledge_refinery.config_ops import set_active_vault
from knowledge_refinery.front_matter import split_front_matter
from knowledge_refinery.mcp_server import refinery_apply_tag_merge
from knowledge_refinery.mcp_server import refinery_archive_memory
from knowledge_refinery.mcp_server import refinery_get_memory
from knowledge_refinery.mcp_server import refinery_preview_tag_merge
from knowledge_refinery.mcp_server import refinery_record_experience
from knowledge_refinery.mcp_server import refinery_record_memory
from knowledge_refinery.mcp_server import refinery_tag_merge_status
from knowledge_refinery.mcp_server import refinery_undo_tag_merge
from knowledge_refinery.mcp_server import refinery_validate
from knowledge_refinery.tag_taxonomy import TAG_TAXONOMY
from knowledge_refinery.tag_taxonomy import read_tag_taxonomy
from knowledge_refinery.vault_ops import VaultContext
from knowledge_refinery.vault_ops import init_vault
from knowledge_refinery.vault_ops import inspect_maintenance_vault
from knowledge_refinery.vault_ops import setup_project
from tests._support import register_tags


SOURCE = "tech/postgres"
TARGET = "tech/postgresql"
DOMAIN = "domain/data"


@pytest.fixture
def context(tmp_path: Path) -> VaultContext:
    """Seed two projects with colliding IDs, two source and three destination references."""
    vault = tmp_path / "vault"
    init_vault(vault)
    set_active_vault(vault)
    register_tags(vault, DOMAIN, SOURCE, TARGET)
    for owner, tag in (("alpha", SOURCE), ("beta", TARGET)):
        repo = tmp_path / owner
        repo.mkdir()
        setup_project(repo, vault, project_id=owner)
        refinery_record_experience(
            str(repo),
            "Test",
            "Check",
            "completed",
            "Private trial",
            tags=[DOMAIN, tag],
            experience_id="trial",
            evidence=[
                {
                    "type": "file",
                    "path": "trial.py",
                    "retention": "reference",
                    "git_state": "untracked",
                }
            ],
        )
    project = str(tmp_path / "alpha")
    refinery_record_memory(
        project, "Rule", "Summary", ["trial"], tags=[DOMAIN, TARGET], memory_id="local"
    )
    refinery_record_memory(
        project,
        "Shared",
        "Summary",
        ["alpha/trial", "beta/trial"],
        shared=True,
        tags=[TARGET, DOMAIN, SOURCE],
        memory_id="common",
        body="Private body",
    )
    return inspect_maintenance_vault(vault, vault)


def preview(context: VaultContext) -> dict[str, Any]:
    """Read the same proposal before and after writes to compare confirmation IDs."""
    return refinery_preview_tag_merge(None, context, SOURCE, TARGET)


def originals(vault: Path) -> dict[Path, bytes]:
    """Snapshot the dictionary and Markdown, excluding private journal files."""
    return {p: p.read_bytes() for p in [vault / TAG_TAXONOMY, *vault.rglob("*.md")]}


def test_merge_and_undo(context: VaultContext) -> None:
    """Preserve evidence, body bytes, scope and both original tags on a duplicate."""
    vault = Path(context.vault_path)
    trial = vault / "projects/alpha/experiences/trial.md"
    trial.write_bytes(trial.read_bytes() + b"\r\n\r\n  trailing spaces  \r\n")
    old = originals(vault)
    proposal = preview(context)
    assert originals(vault) == old
    assert not (vault / ".refinery-tag-merge").exists()
    assert "Private" not in json.dumps(proposal) and str(vault) not in json.dumps(proposal)
    assert proposal["affected_count"] == 2 and proposal["replacement_count"] == 1
    assert proposal["deduplication_count"] == 1
    assert proposal["target_count"] == 3 and proposal["result_count"] == 4
    token = proposal["confirmation_id"]
    receipt = refinery_apply_tag_merge(None, context, SOURCE, TARGET, token)
    assert receipt["errors_before"] == receipt["errors_after"] == 0
    assert SOURCE not in read_tag_taxonomy(vault).descriptions
    assert trial.read_bytes().endswith(b"\r\n\r\n  trailing spaces  \r\n")
    assert refinery_tag_merge_status(None, context)["operation_id"] == token
    header = refinery_get_memory(None, "common", "shared", vault_context=context)["header"]
    assert isinstance(header, dict) and header["tags"] == [TARGET, DOMAIN]
    new = originals(vault)
    assert refinery_apply_tag_merge(None, context, SOURCE, TARGET, token)["state"] == "applied"
    assert originals(vault) == new
    assert refinery_undo_tag_merge(None, context, token)["state"] == "undone"
    assert read_tag_taxonomy(vault).descriptions[SOURCE] == "Test: " + SOURCE
    assert refinery_validate(context)["valid"]
    for path, original in old.items():
        if path.suffix != ".md" or path.read_bytes() == original:
            continue
        before, body = split_front_matter(original.decode())
        after, restored = split_front_matter(path.read_text())
        assert body == restored
        assert before.pop("updated_at") != after.pop("updated_at")
        assert after == before
    with pytest.raises(ValueError, match="stale"):
        refinery_apply_tag_merge(None, context, SOURCE, TARGET, token)


def test_unsafe_merges_are_rejected(context: VaultContext, tmp_path: Path) -> None:
    """Neither a repo binding, a stale vault ID nor a non-leaf can authorize removal."""
    with pytest.raises(ValueError, match="vault-wide"):
        refinery_preview_tag_merge(str(tmp_path / "alpha"), context, SOURCE, TARGET)
    with pytest.raises(ValueError, match="vault-wide"):
        preview(replace(context, project_id="alpha"))
    with pytest.raises(ValueError, match="vault_id"):
        preview(replace(context, vault_id="wrong"))
    for dest in (SOURCE, "tech", "tech/absent", DOMAIN):
        with pytest.raises(ValueError):
            refinery_preview_tag_merge(None, context, SOURCE, dest)
    register_tags(Path(context.vault_path), SOURCE + "/child")
    with pytest.raises(ValueError, match="leaf"):
        preview(context)


def test_archive_and_unreadable_block_merge(context: VaultContext) -> None:
    """Archived source references and unreadable documents cannot vanish from a preview."""
    header = refinery_get_memory(None, "common", "shared", vault_context=context)["header"]
    assert isinstance(header, dict)
    token = preview(context)["confirmation_id"]
    refinery_archive_memory(
        None, "common", "Old", header["updated_at"], shared=True, vault_context=context
    )
    path = Path(context.vault_path) / "shared/memory/broken.md"
    path.write_text("broken")
    proposal = preview(context)
    assert proposal["archived"][0]["id"] == "common"
    assert len(proposal["blockers"]) == 2 and proposal["confirmation_id"] is None
    with pytest.raises(ValueError, match="blocked"):
        refinery_apply_tag_merge(None, context, SOURCE, TARGET, token)


@pytest.mark.parametrize("change", ["body", "reference", "taxonomy", "target"])
def test_stale_preview(context: VaultContext, tmp_path: Path, change: str) -> None:
    """Revalidate additions, unchanged-timestamp edits and the destination set."""
    vault = Path(context.vault_path)
    token = preview(context)["confirmation_id"]
    if change == "reference":
        refinery_record_experience(
            str(tmp_path / "beta"),
            "New",
            "Check",
            "completed",
            "Result",
            experience_id="new",
            tags=[DOMAIN, SOURCE],
        )
    elif change == "taxonomy":
        register_tags(vault, "task/check")
    else:
        owner = "alpha" if change == "body" else "beta"
        path = vault / "projects" / owner / "experiences/trial.md"
        path.write_bytes(path.read_bytes() + b"manual change")
    old = originals(vault)
    with pytest.raises(ValueError, match="stale"):
        refinery_apply_tag_merge(None, context, SOURCE, TARGET, token)
    assert originals(vault) == old


def test_undo_requires_current_documents(context: VaultContext) -> None:
    """A later edit survives an attempted undo, including its dictionary revision."""
    vault = Path(context.vault_path)
    token = preview(context)["confirmation_id"]
    refinery_apply_tag_merge(None, context, SOURCE, TARGET, token)
    path = vault / "shared/memory/common.md"
    path.write_bytes(path.read_bytes() + b"new note")
    old = originals(vault)
    with pytest.raises(ValueError, match="undo conflict"):
        refinery_undo_tag_merge(None, context, token)
    assert originals(vault) == old


def test_failure_restores_all_files(
    context: VaultContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed dictionary write after replacing documents rolls back exact file bytes."""
    vault = Path(context.vault_path)
    old = originals(vault)
    write = tag_transaction.atomic_write_text

    def fail_dictionary(path: Path, content: str) -> None:
        """Fail the last replacement only, while permitting document recovery."""
        if path.name == TAG_TAXONOMY:
            raise OSError("Disk full")
        write(path, content)

    monkeypatch.setattr(tag_transaction, "atomic_write_text", fail_dictionary)
    with pytest.raises(OSError, match="Disk full"):
        refinery_apply_tag_merge(
            None, context, SOURCE, TARGET, preview(context)["confirmation_id"]
        )
    assert originals(vault) == old
    assert refinery_tag_merge_status(None, context) == {"state": "none"}


def test_concurrent_writer_waits(
    context: VaultContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A writer arriving during a merge must validate against the committed dictionary."""
    started = Event()
    release = Event()
    writing = Event()
    write = tag_transaction.atomic_write_text

    def pause(path: Path, content: str) -> None:
        """Hold the merge before the final dictionary replacement."""
        if path.name == TAG_TAXONOMY:
            started.set()
            assert release.wait(10)
        write(path, content)

    def record() -> None:
        """Attempt a new reference to the retiring tag from another writer."""
        writing.set()
        refinery_record_experience(
            str(tmp_path / "beta"),
            "Late",
            "Test",
            "completed",
            "Late",
            experience_id="late",
            tags=[DOMAIN, SOURCE],
        )

    monkeypatch.setattr(tag_transaction, "atomic_write_text", pause)
    token = preview(context)["confirmation_id"]
    with ThreadPoolExecutor() as pool:
        merge = pool.submit(refinery_apply_tag_merge, None, context, SOURCE, TARGET, token)
        assert started.wait(10)
        writer = pool.submit(record)
        assert writing.wait(10)
        release.set()
        assert merge.result()["state"] == "applied"
        with pytest.raises(ValueError, match="Unregistered"):
            writer.result()
    assert refinery_validate(context)["valid"]


@pytest.mark.parametrize("recovery", ["manual", "conflict", "next-writer"])
def test_process_exit_recovery(context: VaultContext, recovery: str) -> None:
    """Abrupt exit leaves a recoverable journal without erasing a later external edit."""
    vault = Path(context.vault_path)
    old = originals(vault)
    token = preview(context)["confirmation_id"]
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os
from knowledge_refinery import tag_transaction
from knowledge_refinery.config_ops import get_active_vault
from knowledge_refinery.mcp_server import refinery_apply_tag_merge
from knowledge_refinery.vault_ops import inspect_maintenance_vault
vault=get_active_vault()
context=inspect_maintenance_vault(vault,vault)
write=tag_transaction.atomic_write_text
def crash(path,content):
    write(path,content)
    if path.suffix==".md":
        os._exit(71)
tag_transaction.atomic_write_text=crash
refinery_apply_tag_merge(None,context,"tech/postgres","tech/postgresql",os.environ["TOKEN"])
""",
        ],
        env={**os.environ, "TOKEN": token},
        timeout=20,
    )
    assert result.returncode == 71
    assert refinery_tag_merge_status(None, context)["state"] == "interrupted"
    trial = vault / "projects/alpha/experiences/trial.md"
    assert trial.read_bytes() != old[trial]
    if recovery == "next-writer":
        register_tags(vault, "task/follow-up")
        assert trial.read_bytes() == old[trial]
        assert "task/follow-up" in read_tag_taxonomy(vault).descriptions
        assert refinery_tag_merge_status(None, context) == {"state": "none"}
    elif recovery == "conflict":
        trial.write_bytes(trial.read_bytes() + b"edited")
        with pytest.raises(ValueError, match="recovery conflict"):
            refinery_undo_tag_merge(None, context, token)
        assert trial.read_bytes().endswith(b"edited")
    else:
        assert refinery_undo_tag_merge(None, context, token)["state"] == "recovered"
        assert originals(vault) == old


def test_reject_redirected_storage(context: VaultContext, tmp_path: Path) -> None:
    """Do not traverse a redirected knowledge directory, even for read-only previews."""
    (Path(context.vault_path) / "shared/memory/external").symlink_to(tmp_path / "beta")
    with pytest.raises(ValueError, match="symlink"):
        preview(context)


def test_post_validation_rolls_back(
    context: VaultContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new validation failure after dictionary removal must restore both kinds of file."""
    vault = Path(context.vault_path)
    old = originals(vault)
    token = preview(context)["confirmation_id"]

    def validate(selected: VaultContext) -> dict[str, object]:
        """Simulate an integrity problem visible only after the last replacement."""
        assert selected == context
        errors = [] if SOURCE in read_tag_taxonomy(vault).descriptions else [{"error": "invalid"}]
        return {"errors": errors}

    monkeypatch.setattr("knowledge_refinery.mcp_server.refinery_validate", validate)
    with pytest.raises(ValueError, match="validation errors"):
        refinery_apply_tag_merge(None, context, SOURCE, TARGET, token)
    assert originals(vault) == old

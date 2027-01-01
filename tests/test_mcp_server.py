from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
import json
from pathlib import Path
from typing import Any
from typing import cast

import anyio
import pytest
import yaml

from knowledge_refinery import experience_ops
from knowledge_refinery.cli import main
from knowledge_refinery.config_ops import set_active_vault
from knowledge_refinery.front_matter import render_front_matter
from knowledge_refinery.instruction_schema import TargetEdit
from knowledge_refinery.mcp_server import mcp
from knowledge_refinery.mcp_server import refinery_archive_handoff
from knowledge_refinery.mcp_server import refinery_archive_memory
from knowledge_refinery.mcp_server import refinery_browse_knowledge_tags
from knowledge_refinery.mcp_server import refinery_create_handoff
from knowledge_refinery.mcp_server import refinery_delete_handoff
from knowledge_refinery.mcp_server import refinery_deliver_context
from knowledge_refinery.mcp_server import refinery_get_context
from knowledge_refinery.mcp_server import refinery_get_experience
from knowledge_refinery.mcp_server import refinery_get_handoff
from knowledge_refinery.mcp_server import refinery_get_instruction_change
from knowledge_refinery.mcp_server import refinery_get_issue
from knowledge_refinery.mcp_server import refinery_get_memory
from knowledge_refinery.mcp_server import refinery_get_project_metadata
from knowledge_refinery.mcp_server import refinery_info
from knowledge_refinery.mcp_server import refinery_list_contexts
from knowledge_refinery.mcp_server import refinery_list_handoffs
from knowledge_refinery.mcp_server import refinery_list_instruction_targets
from knowledge_refinery.mcp_server import refinery_list_issues
from knowledge_refinery.mcp_server import refinery_list_projects
from knowledge_refinery.mcp_server import refinery_record_experience
from knowledge_refinery.mcp_server import refinery_record_instruction_change
from knowledge_refinery.mcp_server import refinery_record_memory
from knowledge_refinery.mcp_server import refinery_review_instructions
from knowledge_refinery.mcp_server import refinery_search_experiences
from knowledge_refinery.mcp_server import refinery_search_instruction_history
from knowledge_refinery.mcp_server import refinery_search_knowledge_tags
from knowledge_refinery.mcp_server import refinery_search_memory
from knowledge_refinery.mcp_server import refinery_sidebar_project_status
from knowledge_refinery.mcp_server import refinery_sidebar_tag_inventory
from knowledge_refinery.mcp_server import refinery_tag_merge_status
from knowledge_refinery.mcp_server import refinery_update_context
from knowledge_refinery.mcp_server import refinery_update_project_metadata
from knowledge_refinery.mcp_server import refinery_update_tag_description
from knowledge_refinery.mcp_server import refinery_validate
from knowledge_refinery.mcp_server import refinery_vault_status
from knowledge_refinery.mcp_server import serve
from knowledge_refinery.storage_ops import interprocess_lock
from knowledge_refinery.tag_ops import TAG_TAXONOMY
from knowledge_refinery.vault_ops import VaultContext
from knowledge_refinery.vault_ops import disable_project
from knowledge_refinery.vault_ops import init_vault
from knowledge_refinery.vault_ops import read_vault_id
from knowledge_refinery.vault_ops import setup_project
from tests._support import register_tags
from tests._support import write_markdown_document


def configured_mcp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "refinery"
    project = tmp_path / "pybr"
    project.mkdir()
    init_vault(vault)
    setup_project(project, vault, project_id="pybr")
    register_tags(vault, "domain/test", "task/testing", "task/search", "task/import")
    set_active_vault(vault)
    return vault


def test_sidebar_project_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check a supplied root without opting in a disabled or unrelated repository."""
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    assert refinery_sidebar_project_status(str(project)) == {
        "ready": True,
        "enabled": True,
        "vault_match": True,
        "project_id": "pybr",
        "active_vault_id": read_vault_id(vault),
    }
    with pytest.raises(ValueError, match="absolute"):
        refinery_sidebar_project_status(".")
    assert not refinery_sidebar_project_status(str(tmp_path))["ready"]
    inventory = refinery_sidebar_tag_inventory(str(project))
    assert {tag["tag"] for tag in inventory["tags"]} >= {"domain", "domain/test", "task/search"}
    assert not inventory["all_projects"]
    disable_project(project)
    with pytest.raises(ValueError, match="disabled"):
        refinery_sidebar_tag_inventory(str(project), all_projects=True)
    assert not refinery_sidebar_project_status(str(project))["ready"]


def test_sidebar_merge_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the UI can discover maintenance actions as app tools, with closed schemas."""
    vault = configured_mcp(tmp_path, monkeypatch)
    context = VaultContext(str(vault), str(read_vault_id(vault)))
    assert refinery_tag_merge_status(None, context) == {"state": "none"}
    tools = {tool.name: tool for tool in anyio.run(mcp.list_tools)}
    for name in ("tag_merge_status", "preview_tag_merge", "apply_tag_merge", "undo_tag_merge"):
        tool = tools[f"refinery_{name}"]
        assert tool.meta == {"ui": {"visibility": ["app"]}}
        assert tool.inputSchema["additionalProperties"] is False
        assert {"vault_context", "project_path"} <= set(tool.inputSchema["required"])
        if name in ("tag_merge_status", "preview_tag_merge"):
            assert tool.annotations and tool.annotations.readOnlyHint


def test_issue_mcp_reads_share_cli_filters_history_and_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    monkeypatch.chdir(tmp_path)
    assert main(["issue", "create", "--title", "Unassigned", "--json"]) == 0
    capsys.readouterr()
    assert (
        main(
            [
                "issue",
                "create",
                "--title",
                "Task",
                "--done-when",
                "Tested",
                "--project",
                "pybr",
                "--tag",
                "review",
                "--json",
            ]
        )
        == 0
    )
    issue_id = json.loads(capsys.readouterr().out)["id"]
    assert (
        main(
            [
                "issue",
                "update",
                issue_id,
                "--expected-revision",
                "1",
                "--status",
                "ready",
                "--reason",
                "Scoped",
                "--json",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert (
        main(
            [
                "issue",
                "list",
                "--project",
                "pybr",
                "--status",
                "ready",
                "--tag",
                "review",
                "--json",
            ]
        )
        == 0
    )
    rows = refinery_list_issues("pybr", "ready", "review")
    assert rows == json.loads(capsys.readouterr().out)
    assert len(rows) == 1 and "history" not in rows[0] and rows[0]["id"] == issue_id
    assert len(refinery_list_issues()) == 2 and refinery_list_issues(status="done") == []
    assert main(["issue", "show", issue_id, "--json"]) == 0
    detail = refinery_get_issue(issue_id)
    assert detail == json.loads(capsys.readouterr().out)
    assert detail["revision"] == 2 and detail["history"] and detail["done_when"] == "Tested"


def test_mcp_context_lifecycle_and_revisions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    repo = str(tmp_path / "pybr")
    target = "PreToolUse/Bash"
    path = vault / "projects/pybr/context/PreToolUse/Bash.md"
    unset = refinery_get_context(repo, target)
    assert unset == {"target": target, "body": None, "revision": None}
    assert {"target": target, "revision": None} in refinery_list_contexts(repo)
    assert not path.parent.exists()

    saved = refinery_update_context(repo, target, "注文スキーマの管理元は sales-core。")
    assert saved["revision"] and saved == refinery_get_context(repo, target)
    other = refinery_update_context(repo, "SubagentStart", "schemaの変更先は sales-core。")
    with pytest.raises(ValueError, match="conflict"):
        refinery_update_context(repo, target, "blind replacement")
    with pytest.raises(ValueError, match="requires"):
        refinery_update_context(repo, target, None)
    with pytest.raises(ValueError, match="blank"):
        refinery_update_context(repo, target, " ", saved["revision"])
    revised = refinery_update_context(
        repo, target, "共通スキーマは order-schema が管理する。", saved["revision"]
    )
    assert revised["revision"] != saved["revision"]
    assert path.read_text(encoding="utf-8") == revised["body"]
    assert refinery_deliver_context(repo, target) == {
        "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": revised["body"]}
    }
    path.write_text("編集済み", encoding="utf-8")
    with pytest.raises(ValueError, match="conflict"):
        refinery_update_context(repo, target, None, revised["revision"])
    current = refinery_get_context(repo, target)
    assert current["body"] == "編集済み"
    assert refinery_update_context(repo, target, None, current["revision"]) == unset
    assert not path.exists() and refinery_get_context(repo, target) == unset
    assert refinery_deliver_context(repo, target) == {}
    assert refinery_get_context(repo, "SubagentStart") == other


def test_mcp_context_selects_one_verified_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    other = tmp_path / "other"
    other.mkdir()
    setup_project(other, vault, project_id="other")
    target = "PreToolUse/apply_patch"
    status = refinery_vault_status(str(vault))
    context = VaultContext(**cast(dict[str, Any], status["vault_context"]))
    with pytest.raises(ValueError, match="requires vault_context.project_id"):
        refinery_update_context(None, target, "unscoped", vault_context=context)
    scoped = replace(context, project_id="pybr")
    with pytest.raises(ValueError, match="cannot be used together"):
        refinery_get_context(str(project), target, vault_context=scoped)
    with pytest.raises(ValueError, match="Unknown context target"):
        refinery_update_context(str(project), "../project", "invalid")
    disable_project(project)
    with pytest.raises(ValueError, match="disabled"):
        refinery_update_context(str(project), target, "disabled")
    with pytest.raises(ValueError, match="vault_id"):
        refinery_update_context(None, target, "stale", vault_context=replace(scoped, vault_id="0"))
    assert not (vault / "projects/pybr/context").exists()
    saved = refinery_update_context(None, target, "明示したvault保守", vault_context=scoped)
    assert refinery_get_context(None, target, vault_context=scoped) == saved
    assert refinery_get_context(str(other), target)["body"] is None


@pytest.mark.parametrize(
    "legacy_settings", [{"enabled": True, "model": "gpt-5.6-luna"}, "invalid"]
)
def test_mcp_ignores_removed_deep_search_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, legacy_settings: object
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    config = tmp_path / "config.yaml"
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    raw["deep_search"] = legacy_settings
    config.write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setattr(mcp, "run", lambda **kwargs: None)

    serve()

    names = {tool.name for tool in anyio.run(mcp.list_tools)}
    assert "refinery_deep_search" not in names
    assert {"refinery_search_experiences", "refinery_search_memory"} <= names
    assert refinery_search_experiences(str(tmp_path / "pybr")) == []
    assert refinery_search_memory(str(tmp_path / "pybr")) == []


def test_local_mcp_records_searches_and_validates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"

    register_tags(vault, "domain/ml")
    recorded = refinery_record_experience(
        project_path=str(project),
        title="Boruta検証",
        purpose="特徴量を選択する",
        status="completed",
        body="## 試したこと\n\nBoruta\n",
        evidence=[
            {
                "type": "file",
                "path": "notebooks/boruta.ipynb",
                "git_state": "untracked",
                "retention": "reference",
            }
        ],
        tags=["domain/ml"],
        confidence="medium",
        experience_id="boruta-trial",
    )

    metadata = refinery_get_project_metadata(str(project))
    assert metadata["project_id"] == "pybr"
    assert refinery_list_projects() == [metadata]
    updated_metadata = refinery_update_project_metadata(
        project_path=str(project),
        name="Pybr",
        summary="特徴量選択の実験プロジェクト",
        tags=["ml"],
        technologies=["Python"],
        expected_updated_at=str(metadata["updated_at"]),
    )
    assert updated_metadata["summary"] == "特徴量選択の実験プロジェクト"
    tagged_metadata = refinery_update_project_metadata(
        project_path=str(project),
        tags=["ml", "feature-selection"],
        expected_updated_at=str(updated_metadata["updated_at"]),
    )
    assert tagged_metadata["name"] == "Pybr"
    assert tagged_metadata["summary"] == "特徴量選択の実験プロジェクト"
    assert tagged_metadata["tags"] == ["ml", "feature-selection"]
    assert tagged_metadata["technologies"] == ["Python"]
    assert refinery_list_projects() == [tagged_metadata]
    assert refinery_info() == {
        "version": "0.11.0",
        "schema_version": 2,
        "project_metadata_schema_version": 1,
        "tag_taxonomy_schema_version": 2,
        "handoff_schema_version": 1,
        "instruction_schema_version": 1,
        "active_vault_id": read_vault_id(vault),
    }
    assert recorded["experience_id"] == "boruta-trial"
    assert recorded["updated_at"]
    assert (
        refinery_search_experiences(
            project_path=str(project),
            evidence_types=["file"],
            experience_ids=["boruta-trial"],
        )[0]["id"]
        == "boruta-trial"
    )
    header = refinery_get_experience(str(project), "boruta-trial")["header"]
    assert isinstance(header, dict)
    assert header["confidence"] == "medium"

    memory = refinery_record_memory(
        project_path=str(project),
        title="特徴量選択の原則",
        summary="相関グループも確認する",
        source_experiences=["boruta-trial"],
        confidence="medium",
        memory_id="feature-selection",
        tags=["domain/ml"],
    )
    assert memory["memory_id"] == "feature-selection"
    assert memory["updated_at"]
    read_memory = refinery_get_memory(str(project), "feature-selection")
    assert read_memory["header"]["summary"] == "相関グループも確認する"
    assert (
        refinery_search_memory(project_path=str(project), source_experiences=["boruta-trial"])[0][
            "id"
        ]
        == "feature-selection"
    )
    assert refinery_validate() == {"valid": True, "checked": 4, "errors": []}


def test_mcp_browses_searches_and_describes_knowledge_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    register_tags(vault, "issue/performance", "issue/performance/timeout")
    project = tmp_path / "pybr"
    refinery_record_experience(
        project_path=str(project),
        title="検索性能",
        purpose="timeoutを調査する",
        status="completed",
        body="調査結果",
        tags=["domain/test", "issue/performance/timeout"],
        experience_id="search-timeout",
    )

    root = refinery_browse_knowledge_tags(str(project))
    issue = next(item for item in root["tags"] if item["tag"] == "issue")
    assert issue["description"] == "発生した問題や障害の分類"
    assert issue["document_count"] == 1
    children = refinery_browse_knowledge_tags(str(project), parent_tag="issue")
    assert [item["tag"] for item in children["tags"]] == ["issue/performance"]

    described = refinery_update_tag_description(
        project_path=str(project),
        tag="issue/performance",
        description="実行速度と資源効率の問題",
        expected_updated_at=root["taxonomy_updated_at"],
    )
    assert described["taxonomy_updated_at"]
    matches = refinery_search_knowledge_tags(str(project), terms=["資源効率"])
    assert [item["tag"] for item in matches["tags"]] == ["issue/performance"]
    assert refinery_validate() == {"valid": True, "checked": 3, "errors": []}


def test_validate_reports_malformed_tag_taxonomy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    (vault / TAG_TAXONOMY).write_text(
        "schema_version: 1\nupdated_at: invalid\ntags: {}\n", encoding="utf-8"
    )

    result = refinery_validate()

    assert result["valid"] is False
    assert result["errors"][0]["path"] == TAG_TAXONOMY
    assert "ISO 8601" in result["errors"][0]["error"]


def test_mcp_reads_qualified_experience_and_shared_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    first = tmp_path / "pybr"
    second = tmp_path / "vision"
    second.mkdir()
    setup_project(second, vault, project_id="vision")
    for project, experience_id in ((first, "first-trial"), (second, "second-trial")):
        refinery_record_experience(
            project_path=str(project),
            title=experience_id,
            purpose="shared evidence",
            status="completed",
            body=f"body for {experience_id}",
            experience_id=experience_id,
            tags=["domain/test"],
        )

    qualified = refinery_get_experience(str(first), "vision/second-trial")
    assert qualified["body"] == "body for second-trial"
    recorded = refinery_record_memory(
        project_path=str(first),
        title="shared rule",
        summary="works in two projects",
        source_experiences=["pybr/first-trial", "vision/second-trial"],
        shared=True,
        memory_id="shared-rule",
        tags=["domain/test"],
    )
    memory = refinery_get_memory(str(first), "shared-rule", scope="shared")

    assert memory["header"]["source_experiences"] == [
        "pybr/first-trial",
        "vision/second-trial",
    ]
    assert memory["header"]["updated_at"] == recorded["updated_at"]
    shared_entry = refinery_search_memory(
        str(first), memory_ids=["shared-rule"], scopes=["shared"]
    )[0]
    assert shared_entry["scope"] == "shared"
    assert shared_entry["project_id"] is None


def test_memory_update_requires_current_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    refinery_record_experience(
        project_path=str(project),
        title="source",
        purpose="support memory",
        status="completed",
        body="source",
        experience_id="source",
        tags=["domain/test"],
    )
    created = refinery_record_memory(
        project_path=str(project),
        title="rule",
        summary="first",
        source_experiences=["source"],
        memory_id="rule",
        tags=["domain/test"],
    )

    with pytest.raises(ValueError, match="expected_updated_at"):
        refinery_record_memory(
            project_path=str(project),
            title="rule",
            summary="unsafe overwrite",
            source_experiences=["source"],
            memory_id="rule",
            tags=["domain/test"],
        )
    with pytest.raises(ValueError, match="stale"):
        refinery_record_memory(
            project_path=str(project),
            title="rule",
            summary="stale overwrite",
            source_experiences=["source"],
            memory_id="rule",
            expected_updated_at="stale",
        )

    updated = refinery_record_memory(
        project_path=str(project),
        title="rule",
        summary="safe update",
        source_experiences=["source"],
        memory_id="rule",
        expected_updated_at=created["updated_at"],
    )
    assert updated["updated_at"] != created["updated_at"]
    assert refinery_get_memory(str(project), "rule")["header"]["summary"] == "safe update"


def test_archived_memory_keeps_its_history_out_of_default_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")
    refinery_record_experience(
        project,
        "Trial",
        "Interpret blanks",
        "completed",
        "v1",
        experience_id="trial",
        tags=["domain/test"],
    )
    revision = "2026-07-01T00:00:00+00:00"
    legacy_header: dict[str, object] = {
        "schema_version": 2,
        "memory_id": "old",
        "scope": "project",
        "project_id": "pybr",
        "title": "Blanks",
        "summary": "Count as zero",
        "source_experiences": ["trial"],
        "tags": ["domain/test", "task/import"],
        "confidence": "high",
        "updated_at": revision,
    }
    body = "Applies to v1.  \nSee the import contract.  "
    nested = vault / "projects/pybr/memory/imports/old.md"
    nested.parent.mkdir()
    nested.write_text(f"{render_front_matter(legacy_header)}\n{body}\n", encoding="utf-8")
    assert refinery_get_memory(project, "old")["header"]["status"] == "active"
    assert refinery_search_memory(project, terms=["blanks"])[0]["status"] == "active"

    refinery_record_memory(
        project,
        "Blanks by format",
        "Check the version",
        ["trial"],
        memory_id="by-format",
        tags=["domain/test"],
    )
    with pytest.raises(ValueError, match="stale"):
        refinery_archive_memory(project, "old", "Covered by format", "stale", "by-format")
    for successor, error in (("missing", "Unknown"), ("project/pybr/old", "itself")):
        with pytest.raises(ValueError, match=error):
            refinery_archive_memory(project, "old", "Covered by format", revision, successor)
    with pytest.raises(ValueError, match="archive_reason"):
        refinery_archive_memory(project, "old", " ", revision)

    archived = refinery_archive_memory(project, "old", "Covered by format", revision, "by-format")
    assert archived["updated_at"] != revision
    history = refinery_get_memory(project, "old")
    assert history["body"] == body
    assert history["header"] == {
        **legacy_header,
        "status": "archived",
        "archive_reason": "Covered by format",
        "superseded_by": "by-format",
        "updated_at": archived["updated_at"],
    }
    assert [entry["id"] for entry in refinery_search_memory(project, terms=["blanks"])] == [
        "by-format"
    ]
    assert refinery_search_memory(project, memory_ids=["old"], all_projects=True) == []
    hits = refinery_search_memory(project, terms=["blanks"], include_archived=True)
    assert {(entry["id"], entry["status"]) for entry in hits} == {
        ("old", "archived"),
        ("by-format", "active"),
    }
    assert (
        refinery_search_knowledge_tags(project, terms=["task/import"])["tags"][0]["document_count"]
        == 0
    )

    refinery_record_memory(
        project,
        "Blanks",
        "Count as zero",
        memory_id="old",
        expected_updated_at=str(archived["updated_at"]),
    )
    assert refinery_get_memory(project, "old")["header"]["superseded_by"] == "by-format"
    assert refinery_search_memory(project, memory_ids=["old"]) == []
    assert refinery_validate()["valid"] is True


def test_vault_validates_successors_across_memory_scopes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "shared"
    project.mkdir()
    setup_project(project, vault, project_id="shared")
    for repo in (project, tmp_path / "pybr"):
        refinery_record_experience(
            str(repo),
            "Trial",
            "Check scope",
            "completed",
            "Observed",
            experience_id="trial",
            tags=["domain/test"],
        )
    local = refinery_record_memory(
        str(project), "Local", "Before", ["trial"], memory_id="rule", tags=["domain/test"]
    )
    common = refinery_record_memory(
        str(project),
        "Shared",
        "After",
        ["shared/trial", "pybr/trial"],
        shared=True,
        memory_id="rule",
        tags=["domain/test"],
    )
    context = VaultContext(str(vault), str(read_vault_id(vault)))
    with pytest.raises(ValueError, match="requires vault_context.project_id"):
        refinery_archive_memory(
            None, "rule", "Merged", str(local["updated_at"]), vault_context=context
        )
    refinery_archive_memory(
        str(project), "rule", "Merged", str(local["updated_at"]), "shared/rule"
    )
    with pytest.raises(ValueError, match="active memory"):
        refinery_archive_memory(
            None,
            "rule",
            "Back to local",
            str(common["updated_at"]),
            "project/shared/rule",
            shared=True,
            vault_context=context,
        )
    retired = refinery_archive_memory(
        None,
        "rule",
        "Format withdrawn",
        str(common["updated_at"]),
        shared=True,
        vault_context=context,
    )
    assert retired["superseded_by"] is None
    assert refinery_search_memory(str(project)) == []
    assert refinery_validate()["valid"] is True

    path = vault / str(common["path"])
    for reference, error in (("project/shared/rule", "cycle"), ("missing", "Unknown")):
        write_markdown_document(path, {**retired, "superseded_by": reference}, "After")
        report = refinery_validate()
        assert report["valid"] is False
        assert any(
            item["path"] == common["path"] and error in item["error"] for item in report["errors"]
        )


def test_experience_update_requires_current_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    created = refinery_record_experience(
        project_path=str(project),
        title="trial",
        purpose="first",
        status="completed",
        body="first",
        experience_id="trial",
        tags=["domain/test"],
    )

    with pytest.raises(ValueError, match="expected_updated_at"):
        refinery_record_experience(
            project_path=str(project),
            title="trial",
            purpose="unsafe",
            status="completed",
            body="unsafe",
            experience_id="trial",
            tags=["domain/test"],
        )
    with pytest.raises(ValueError, match="stale"):
        refinery_record_experience(
            project_path=str(project),
            title="trial",
            purpose="stale",
            status="completed",
            body="stale",
            experience_id="trial",
            expected_updated_at="stale",
        )

    updated = refinery_record_experience(
        project_path=str(project),
        title="trial",
        purpose="safe",
        status="completed",
        body="safe",
        experience_id="trial",
        expected_updated_at=created["updated_at"],
    )
    assert updated["updated_at"] != created["updated_at"]
    assert refinery_get_experience(str(project), "trial")["body"] == "safe"


def test_malformed_memory_does_not_block_healthy_reads_or_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    refinery_record_experience(
        project_path=str(project),
        title="source",
        purpose="support memory",
        status="completed",
        body="source",
        experience_id="source",
        tags=["domain/test"],
    )
    refinery_record_memory(
        project_path=str(project),
        title="healthy",
        summary="healthy",
        source_experiences=["source"],
        memory_id="healthy",
        tags=["domain/test"],
    )
    (vault / "shared" / "memory" / "broken.md").write_text("not front matter\n", encoding="utf-8")

    assert refinery_get_memory(str(project), "healthy")["body"] == "healthy"
    assert [entry["id"] for entry in refinery_search_memory(str(project))] == ["healthy"]
    assert refinery_validate()["valid"] is False


def test_record_returns_own_revision_when_another_write_follows_unlock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")

    @contextmanager
    def write_after_unlock(target: Path) -> Iterator[None]:
        with interprocess_lock(target):
            yield
        monkeypatch.setattr(experience_ops, "interprocess_lock", interprocess_lock)
        current = cast(dict[str, str], refinery_get_experience(project, "trial")["header"])
        refinery_record_experience(
            project,
            "B",
            "Test",
            "completed",
            "B",
            experience_id="trial",
            expected_updated_at=current["updated_at"],
        )

    monkeypatch.setattr(experience_ops, "interprocess_lock", write_after_unlock)
    saved = refinery_record_experience(
        project, "A", "Test", "completed", "A", experience_id="trial", tags=["domain/test"]
    )
    with pytest.raises(ValueError, match="stale"):
        refinery_record_experience(
            project,
            "A",
            "Test",
            "completed",
            "A2",
            experience_id="trial",
            expected_updated_at=saved["updated_at"],
        )
    assert refinery_get_experience(project, "trial")["body"] == "B"


def test_multiline_fields_round_trip_with_indented_yaml_separator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")
    goal = "背景\n---\n目的"
    first = refinery_create_handoff(project, "作業", "初版", "完了", "本文", handoff_id="first")
    previous = cast(dict[str, str], first["header"])
    saved = refinery_create_handoff(
        project,
        "作業",
        goal,
        "完了",
        "本文",
        handoff_id="next",
        supersedes="first",
        expected_updated_at=previous["updated_at"],
    )
    assert cast(dict[str, str], saved["header"])["goal"] == goal
    assert refinery_get_handoff("pybr", "next") == saved


def test_generated_ids_are_usable_for_japanese_titles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")
    source = refinery_record_experience(
        project, "検証", "目的", "completed", "結果", tags=["domain/test"]
    )
    titles = ["検証の前提", "記録の基準"]
    for title in titles:
        refinery_record_memory(
            project, title, "要約", [source["experience_id"]], tags=["domain/test"]
        )
    assert {entry["title"] for entry in refinery_search_memory(project)} == set(titles)
    assert refinery_validate()["valid"]


def test_nested_experience_can_be_referenced_and_updated_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")
    original = refinery_record_experience(
        project, "Trial", "Test", "completed", "v1", experience_id="trial", tags=["domain/test"]
    )
    path = vault / original["path"]
    nested = path.parent / "imports" / path.name
    nested.parent.mkdir()
    path.rename(nested)

    refinery_record_memory(project, "Rule", "Summary", ["trial"], tags=["domain/test"])
    with pytest.raises(ValueError, match="already exists"):
        refinery_record_experience(
            project,
            "Trial",
            "Test",
            "completed",
            "v2",
            experience_id="trial",
            tags=["domain/test"],
        )
    saved = refinery_record_experience(
        project,
        "Trial",
        "Test",
        "completed",
        "v2",
        experience_id="trial",
        expected_updated_at=original["updated_at"],
    )
    assert vault / saved["path"] == nested
    assert refinery_get_experience(project, "trial")["body"] == "v2"
    assert refinery_validate()["valid"]

    path.write_bytes(nested.read_bytes())
    assert "duplicate" in str(refinery_validate()["errors"])
    with pytest.raises(ValueError, match="Ambiguous"):
        refinery_record_experience(
            project,
            "Trial",
            "Test",
            "completed",
            "v3",
            experience_id="trial",
            expected_updated_at=saved["updated_at"],
        )


def test_validate_rejects_path_project_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    refinery_record_experience(
        project_path=str(project),
        title="mismatch",
        purpose="validate location",
        status="completed",
        body="body",
        experience_id="mismatch",
        tags=["domain/test", "task/import"],
    )
    path = vault / "projects" / "pybr" / "experiences" / "mismatch.md"
    text = path.read_text(encoding="utf-8").replace("project_id: pybr", "project_id: other")
    path.write_text(text, encoding="utf-8")

    result = refinery_validate()

    assert result["valid"] is False
    assert "must match path project" in str(result["errors"])
    assert refinery_search_experiences(str(project)) == []
    assert (
        refinery_search_knowledge_tags(str(project), terms=["task/import"])["tags"][0][
            "document_count"
        ]
        == 0
    )


def test_validate_rejects_invalid_project_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    path = vault / "projects" / "pybr" / "project.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("name: pybr", "name: ''"),
        encoding="utf-8",
    )

    result = refinery_validate()

    assert result["valid"] is False
    assert result["checked"] == 1
    assert result["errors"] == [
        {
            "path": "projects/pybr/project.yaml",
            "error": "project metadata requires a non-empty name",
        }
    ]


def test_validate_rejects_filename_that_does_not_match_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    refinery_record_experience(
        project_path=str(project),
        title="filename mismatch",
        purpose="validate location",
        status="completed",
        body="body",
        experience_id="canonical-id",
        tags=["domain/test"],
    )
    original = vault / "projects" / "pybr" / "experiences" / "canonical-id.md"
    original.rename(original.with_name("wrong-name.md"))

    result = refinery_validate()

    assert result["valid"] is False
    assert "filename must match document ID" in str(result["errors"])
    assert refinery_search_experiences(str(project)) == []
    with pytest.raises(ValueError, match="Unknown source experience"):
        refinery_record_memory(
            str(project), "Rule", "Summary", ["canonical-id"], tags=["domain/test"]
        )


def test_project_scoped_mcp_rejects_disabled_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    disable_project(project)

    with pytest.raises(ValueError, match="is disabled"):
        refinery_search_memory(project_path=str(project))
    with pytest.raises(ValueError, match="is disabled"):
        refinery_get_project_metadata(project_path=str(project))
    with pytest.raises(ValueError, match="is disabled"):
        refinery_record_experience(
            project_path=str(project),
            title="拒否される記録",
            purpose="無効化を検証する",
            status="completed",
            body="記録しない",
            tags=["domain/test"],
        )


def test_validate_reports_memory_with_missing_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    refinery_record_experience(
        project_path=str(project),
        title="一時的な根拠",
        purpose="参照検証",
        status="completed",
        body="根拠",
        experience_id="temporary-source",
        tags=["domain/test"],
    )
    refinery_record_memory(
        project_path=str(project),
        title="根拠を失うmemory",
        summary="検証対象",
        source_experiences=["temporary-source"],
        memory_id="orphaned-memory",
        tags=["domain/test"],
    )
    (vault / "projects" / "pybr" / "experiences" / "temporary-source.md").unlink()

    result = refinery_validate()

    assert result["valid"] is False
    assert result["checked"] == 2
    assert isinstance(result["errors"], list)
    assert "Unknown source experience" in result["errors"][0]["error"]


def test_mcp_updates_preserve_omitted_fields_and_support_explicit_clear(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    created = refinery_record_experience(
        project_path=str(project),
        title="保持対象",
        purpose="patch semanticsを検証する",
        status="completed",
        body="original",
        evidence=[{"type": "file", "path": "result.txt", "retention": "reference"}],
        tags=["domain/test", "task/testing"],
        confidence="high",
        experience_id="preserved",
    )

    updated = refinery_record_experience(
        project_path=str(project),
        title="保持対象",
        purpose="本文だけ更新する",
        status="completed",
        body="updated",
        experience_id="preserved",
        expected_updated_at=str(created["updated_at"]),
    )
    header = refinery_get_experience(str(project), "preserved")["header"]
    assert header["tags"] == ["domain/test", "task/testing"]
    assert header["evidence"] == [{"type": "file", "path": "result.txt", "retention": "reference"}]
    assert header["confidence"] == "high"

    cleared = refinery_record_experience(
        project_path=str(project),
        title="保持対象",
        purpose="metadataを明示clearする",
        status="completed",
        body="cleared",
        tags=["domain/test"],
        evidence=[],
        clear_confidence=True,
        experience_id="preserved",
        expected_updated_at=str(updated["updated_at"]),
    )
    cleared_header = refinery_get_experience(str(project), "preserved")["header"]
    assert cleared["updated_at"] == cleared_header["updated_at"]
    assert cleared_header["tags"] == ["domain/test"]
    assert cleared_header["evidence"] == []
    assert cleared_header["confidence"] is None

    memory = refinery_record_memory(
        project_path=str(project),
        title="保持するmemory",
        summary="最初の要約",
        source_experiences=["preserved"],
        tags=["domain/test", "task/testing"],
        confidence="medium",
        memory_id="preserved-memory",
    )
    revised_memory = refinery_record_memory(
        project_path=str(project),
        title="保持するmemory",
        summary="更新した要約",
        memory_id="preserved-memory",
        expected_updated_at=str(memory["updated_at"]),
    )
    memory_header = refinery_get_memory(str(project), "preserved-memory")["header"]
    assert memory_header["source_experiences"] == ["preserved"]
    assert memory_header["tags"] == ["domain/test", "task/testing"]
    assert memory_header["confidence"] == "medium"
    assert revised_memory["scope"] == "project"
    assert revised_memory["project_id"] == "pybr"


def test_search_results_expose_fields_needed_for_deterministic_exact_get(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    refinery_record_experience(
        project_path=str(project),
        title="検索候補",
        purpose="候補選択に必要な情報を返す",
        status="inconclusive",
        body="body",
        tags=["domain/test", "task/search"],
        confidence="low",
        experience_id="search-entry",
    )
    refinery_record_memory(
        project_path=str(project),
        title="検索memory",
        summary="exact getへ進める",
        source_experiences=["search-entry"],
        tags=["domain/test", "task/search"],
        confidence="low",
        memory_id="search-memory",
    )

    experience = refinery_search_experiences(str(project), experience_ids=["search-entry"])[0]
    memory = refinery_search_memory(str(project), memory_ids=["search-memory"])[0]

    assert experience == {
        "project_id": "pybr",
        "id": "search-entry",
        "title": "検索候補",
        "kind": "experience",
        "summary": "候補選択に必要な情報を返す",
        "status": "inconclusive",
        "scope": None,
        "confidence": "low",
        "tags": ["domain/test", "task/search"],
        "address": "domain/test",
        "recorded_at": experience["recorded_at"],
        "updated_at": experience["updated_at"],
        "path": "projects/pybr/experiences/search-entry.md",
    }
    assert memory["scope"] == "project"
    assert memory["project_id"] == "pybr"
    assert memory["summary"] == "exact getへ進める"
    assert memory["updated_at"]


def test_mcp_search_rejects_ambiguous_scope_and_invalid_filters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"

    with pytest.raises(ValueError, match="cannot be used together"):
        refinery_search_experiences(str(project), project_ids=["pybr"], all_projects=True)
    with pytest.raises(ValueError, match="Unsupported experience statuses"):
        refinery_search_experiences(str(project), statuses=cast(Any, ["complete"]))


def test_repo_scoped_writes_reject_invalid_project_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    metadata = vault / "projects" / "pybr" / "project.yaml"
    metadata.write_text(
        metadata.read_text(encoding="utf-8").replace("name: pybr", "name: ''"),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="non-empty name"):
        refinery_record_experience(
            project_path=str(project),
            title="拒否対象",
            purpose="invalid metadata gate",
            status="completed",
            body="write must not happen",
            experience_id="must-not-exist",
            tags=["domain/test"],
        )
    assert (
        main(
            [
                "experience",
                "upsert",
                "--project",
                str(project),
                "--title",
                "Trial",
                "--purpose",
                "Test",
                "--experience-id",
                "must-not-exist",
            ]
        )
        == 2
    )
    assert not (vault / "projects" / "pybr" / "experiences" / "must-not-exist.md").exists()


def test_mcp_handoff_lifecycle_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")
    saved = refinery_create_handoff(
        project,
        "検索",
        "原因を直す",
        "回帰テストが通る",
        "src/search.pyに未commit変更。A案は未検証。",
        handoff_id="fix",
    )
    header = cast(dict[str, Any], saved["header"])
    listing = refinery_list_handoffs("pybr")
    assert len(listing) == 1 and "body" not in listing[0]
    assert refinery_get_handoff("pybr", "fix") == saved
    assert refinery_validate() == {"valid": True, "checked": 3, "errors": []}
    archived = refinery_archive_handoff(project, "fix", header["updated_at"])
    assert refinery_list_handoffs("pybr") == []
    revision = cast(dict[str, Any], archived["header"])["updated_at"]
    assert refinery_delete_handoff(project, "fix", revision)["deleted"] is True
    assert refinery_list_handoffs("pybr", include_archived=True) == []

    broken = vault / "projects" / "pybr" / "handoffs" / "broken.md"
    broken.write_text("---\nschema_version: 99\n---\nbody\n", encoding="utf-8")
    result = refinery_validate()
    assert result["valid"] is False
    errors = cast(list[dict[str, str]], result["errors"])
    assert errors[0]["path"] == "projects/pybr/handoffs/broken.md"
    with pytest.raises(ValueError, match="schema_version"):
        refinery_get_handoff("pybr", "broken")


def test_handoff_reads_use_vault_identity_without_local_repositories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    first = refinery_create_handoff(
        str(tmp_path / "pybr"), "First", "Goal", "Done", "First state", handoff_id="same"
    )
    other = tmp_path / "other"
    other.mkdir()
    setup_project(other, vault, project_id="other")
    second = refinery_create_handoff(
        str(other), "Second", "Goal", "Done", "Second state", handoff_id="same"
    )
    disable_project(tmp_path / "pybr")
    other.rename(tmp_path / "unavailable-other")
    monkeypatch.chdir(tmp_path)

    assert refinery_get_handoff(project_id="pybr", handoff_id="same") == first
    assert refinery_get_handoff(project_id="other", handoff_id="same") == second
    listing = refinery_list_handoffs()
    assert [cast(dict[str, Any], row["header"])["project_id"] for row in listing] == [
        "other",
        "pybr",
    ]
    assert all("body" not in row for row in listing)
    assert refinery_list_handoffs(project_id="other") == [listing[0]]
    assert refinery_list_handoffs(task_id="missing") == []

    schemas = {tool.name: tool.inputSchema for tool in anyio.run(mcp.list_tools)}
    assert schemas["refinery_get_handoff"]["required"] == ["project_id", "handoff_id"]
    assert "project_path" not in schemas["refinery_list_handoffs"]["properties"]
    assert schemas["refinery_list_handoffs"]["additionalProperties"] is False
    assert not schemas["refinery_list_handoffs"].get("required")

    # Identity always resolves within the active vault, even for the same IDs.
    empty_vault = tmp_path / "empty-vault"
    init_vault(empty_vault)
    set_active_vault(empty_vault)
    assert refinery_list_handoffs() == []
    with pytest.raises(ValueError, match="Unknown refinery project"):
        refinery_get_handoff("other", "same")


@pytest.mark.parametrize("project_id", ["../pybr", "unknown"])
def test_handoff_reads_reject_invalid_or_unknown_projects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project_id: str
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        refinery_list_handoffs(project_id=project_id)
    with pytest.raises(ValueError):
        refinery_get_handoff(project_id=project_id, handoff_id="one")


@pytest.mark.parametrize("operation", ["create", "archive", "delete"])
@pytest.mark.parametrize("gate", ["disabled", "mismatch", "metadata"])
def test_handoff_tools_enforce_project_access(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    gate: str,
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    saved = refinery_create_handoff(
        str(project), "Task", "Goal", "Done", "State", handoff_id="one"
    )
    before = (vault / "projects" / "pybr" / "handoffs" / "one.md").read_bytes()
    if gate == "disabled":
        disable_project(project)
    elif gate == "mismatch":
        other_vault = tmp_path / "other-vault"
        init_vault(other_vault)
        set_active_vault(other_vault)
    else:
        (vault / "projects" / "pybr" / "project.yaml").write_text(
            "invalid: true\n", encoding="utf-8"
        )
    revision = cast(dict[str, Any], saved["header"])["updated_at"]
    with pytest.raises(ValueError):
        if operation == "create":
            refinery_create_handoff(
                str(project), "Task", "Goal", "Done", "State", handoff_id="two"
            )
        elif operation == "archive":
            refinery_archive_handoff(str(project), "one", revision)
        else:
            refinery_delete_handoff(str(project), "one", revision)
    assert (vault / "projects" / "pybr" / "handoffs" / "one.md").read_bytes() == before


def test_vault_context_supports_cross_project_memory_without_enabled_repositories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    second = tmp_path / "second"
    second.mkdir()
    setup_project(second, vault, project_id="second")
    context = VaultContext(str(vault), str(read_vault_id(vault)))
    for project_id in ("pybr", "second"):
        refinery_record_experience(
            None,
            title="Validated observation",
            purpose="Support a shared principle",
            status="completed",
            body="Independent evidence",
            experience_id="observation",
            vault_context=replace(context, project_id=project_id),
            tags=["domain/test"],
        )
        disable_project(tmp_path / project_id)
    second.rename(tmp_path / "retired-second")

    results = refinery_search_experiences(None, all_projects=True, vault_context=context)
    assert {item["project_id"] for item in results} == {"pybr", "second"}
    selected = refinery_search_experiences(None, project_ids=["second"], vault_context=context)
    assert [item["project_id"] for item in selected] == ["second"]
    source = refinery_get_experience(None, "second/observation", vault_context=context)
    assert source["body"] == "Independent evidence"
    memory = refinery_record_memory(
        None,
        title="Shared principle",
        summary="Verified in two projects",
        shared=True,
        memory_id="shared-principle",
        source_experiences=["pybr/observation", "second/observation"],
        vault_context=context,
        tags=["domain/test"],
    )
    assert memory["project_id"] is None
    assert memory["path"] == "shared/memory/shared-principle.md"
    readback = refinery_get_memory(None, "shared-principle", scope="shared", vault_context=context)
    header = cast(dict[str, object], readback["header"])
    assert header["source_experiences"] == ["pybr/observation", "second/observation"]
    with pytest.raises(ValueError, match="stale"):
        refinery_record_memory(
            None,
            title="Changed",
            summary="Must not save",
            shared=True,
            memory_id="shared-principle",
            expected_updated_at="stale",
            vault_context=context,
        )
    updated = refinery_record_memory(
        None,
        title="Shared principle",
        summary="Clarified wording",
        shared=True,
        memory_id="shared-principle",
        expected_updated_at=str(memory["updated_at"]),
        vault_context=context,
    )
    assert updated["updated_at"] != memory["updated_at"]
    assert (
        refinery_search_memory(None, scopes=["shared"], vault_context=context)[0]["summary"]
        == "Clarified wording"
    )
    with pytest.raises(ValueError, match="disabled"):
        refinery_search_memory(str(tmp_path / "pybr"))
    assert not (vault / ".refinery.yaml").exists()
    assert {p.name for p in (vault / "projects").iterdir() if p.is_dir()} == {"pybr", "second"}
    assert refinery_validate()["valid"] is True


def test_vault_context_preserves_provenance_and_requires_explicit_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    context = VaultContext(str(vault), str(read_vault_id(vault)))
    with pytest.raises(ValueError, match="requires project_ids"):
        refinery_search_experiences(None, vault_context=context)
    with pytest.raises(ValueError, match="project-id/experience-id"):
        refinery_get_experience(None, "observation", vault_context=context)
    with pytest.raises(ValueError, match="explicit project_id"):
        refinery_get_memory(None, "rule", vault_context=context)
    with pytest.raises(ValueError, match="requires vault_context.project_id"):
        refinery_get_project_metadata(None, vault_context=context)
    with pytest.raises(ValueError, match="explicit project_id"):
        refinery_record_memory(
            None, "Rule", "No target", vault_context=context, tags=["domain/test"]
        )
    with pytest.raises(ValueError, match="at least two projects"):
        refinery_record_memory(
            None,
            "Rule",
            "One project",
            shared=True,
            source_experiences=["pybr/one", "pybr/two"],
            vault_context=context,
            tags=["domain/test"],
        )
    with pytest.raises(ValueError, match="Unknown source experience"):
        refinery_record_memory(
            None,
            "Rule",
            "Missing sources",
            shared=True,
            source_experiences=["pybr/one", "second/two"],
            vault_context=context,
            tags=["domain/test"],
        )
    assert not (vault / "shared" / "memory" / "rule.md").exists()


def test_vault_context_repairs_selected_project_and_taxonomy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    context = VaultContext(str(vault), str(read_vault_id(vault)), "pybr")
    metadata = refinery_get_project_metadata(None, vault_context=context)
    updated = refinery_update_project_metadata(
        None,
        str(metadata["updated_at"]),
        summary="Corrected purpose",
        vault_context=context,
    )
    assert refinery_get_project_metadata(None, vault_context=context) == updated
    experience = refinery_record_experience(
        None,
        "Observation",
        "Original purpose",
        "completed",
        "Evidence",
        experience_id="observation",
        tags=["domain/test", "task/search"],
        vault_context=context,
    )
    refinery_record_experience(
        None,
        "Observation",
        "Corrected purpose",
        "completed",
        "Evidence",
        experience_id="observation",
        expected_updated_at=experience["updated_at"],
        vault_context=context,
    )
    assert (
        refinery_search_experiences(None, vault_context=context)[0]["summary"]
        == "Corrected purpose"
    )
    refinery_record_memory(
        None,
        "Project principle",
        "Narrow scope",
        source_experiences=["observation"],
        vault_context=context,
        tags=["domain/test"],
    )
    assert refinery_get_memory(None, "project-principle", vault_context=context)["path"] == (
        "projects/pybr/memory/project-principle.md"
    )
    taxonomy = refinery_browse_knowledge_tags(None, parent_tag="task", vault_context=context)
    refinery_update_tag_description(
        None,
        "task/search",
        "Knowledge retrieval",
        expected_updated_at=taxonomy["taxonomy_updated_at"],
        vault_context=context,
    )
    tags = refinery_search_knowledge_tags(None, ["retrieval"], vault_context=context)
    assert tags["tags"][0]["description"] == "Knowledge retrieval"
    assert tags["tags"][0]["experience_count"] == 1
    assert refinery_validate()["valid"] is True


@pytest.mark.parametrize(
    "gate", ["missing", "mixed", "other-vault", "stale", "unknown-project", "metadata", "relative"]
)
def test_vault_context_rejects_invalid_access_before_read_or_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gate: str
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    valid_context = VaultContext(str(vault), str(read_vault_id(vault)))
    context: VaultContext | None = valid_context
    project_path = None
    if gate == "missing":
        context = None
    elif gate == "mixed":
        project_path = str(tmp_path / "pybr")
        disable_project(tmp_path / "pybr")
    elif gate == "other-vault":
        other = tmp_path / "other"
        init_vault(other)
        # Even a copied marker with the same ID cannot select a different directory.
        (other / ".refinery-vault.yaml").write_bytes((vault / ".refinery-vault.yaml").read_bytes())
        context = replace(valid_context, vault_path=str(other))
    elif gate == "stale":
        context = replace(valid_context, vault_id="0" * 32)
    elif gate == "unknown-project":
        context = replace(valid_context, project_id="unknown")
    elif gate == "metadata":
        (vault / "projects" / "pybr" / "project.yaml").write_text("{}\n", encoding="utf-8")
        context = replace(valid_context, project_id="pybr")
    elif gate == "relative":
        context = replace(valid_context, vault_path=".")
    before = {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()}
    with pytest.raises(ValueError):
        refinery_search_memory(project_path, all_projects=True, vault_context=context)
    with pytest.raises(ValueError):
        refinery_update_tag_description(
            project_path, "task/search", "Must not save", vault_context=context
        )
    assert {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()} == before


def test_empty_vault_has_maintenance_context_without_project_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "vault"
    init_vault(vault)
    set_active_vault(vault)
    status = refinery_vault_status(str(vault))
    assert status["ready"] is True
    context = VaultContext(**cast(dict[str, Any], status["vault_context"]))
    assert refinery_search_memory(None, scopes=["shared"], vault_context=context) == []
    assert refinery_search_experiences(None, all_projects=True, vault_context=context) == []
    assert refinery_browse_knowledge_tags(None, all_projects=True, vault_context=context)["tags"]
    assert refinery_list_projects() == []
    assert not (vault / ".refinery.yaml").exists()
    marker = vault / ".refinery-vault.yaml"
    raw = yaml.safe_load(marker.read_text(encoding="utf-8"))
    del raw["vault_id"]
    marker.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="requires a vault_id"):
        refinery_vault_status(str(vault))


def test_maintenance_context_is_rechecked_after_active_vault_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    context = VaultContext(str(vault), str(read_vault_id(vault)))
    other = tmp_path / "other"
    init_vault(other)
    set_active_vault(other)
    with pytest.raises(ValueError, match="path does not match"):
        refinery_list_projects(vault_context=context)
    with pytest.raises(ValueError, match="path does not match"):
        refinery_validate(vault_context=context)
    with pytest.raises(ValueError, match="path does not match"):
        refinery_record_memory(
            None, "Rule", "Must not save", shared=True, vault_context=context, tags=["domain/test"]
        )
    assert not (other / "shared" / "memory" / "rule.md").exists()
    assert not (vault / "shared" / "memory" / "rule.md").exists()


def test_new_tree_requires_approval_but_its_descendants_do_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")
    revision = refinery_browse_knowledge_tags(project)["taxonomy_updated_at"]
    before = (vault / TAG_TAXONOMY).read_bytes()
    with pytest.raises(ValueError, match="approval"):
        refinery_update_tag_description(project, "platform", "実行環境", revision)
    assert (vault / TAG_TAXONOMY).read_bytes() == before

    root = refinery_update_tag_description(
        project, "platform", "実行環境", revision, approve_new_root=True
    )
    assert root["taxonomy_schema_version"] == 2
    refinery_update_tag_description(
        project, "platform/mac", "macOS", str(root["taxonomy_updated_at"])
    )
    refinery_record_experience(
        project,
        "Trial",
        "Test",
        "completed",
        "Result",
        experience_id="trial",
        tags=["platform/mac", "task/testing", "domain/test"],
    )
    result = refinery_search_experiences(project, tags=["platform", "task/testing"])
    assert [item["address"] for item in result] == ["domain/test"]
    assert refinery_browse_knowledge_tags(project, "platform")["tags"][0]["document_count"] == 1
    assert refinery_validate()["valid"]


@pytest.mark.parametrize(
    ("tags", "message"),
    [
        (None, "exactly one domain"),
        (["domain"], "exactly one domain"),
        (["task/search"], "exactly one domain"),
        (["domain/test", "domain/other"], "exactly one domain"),
        (["domain/unregistered"], "Unregistered.*domain/unregistered"),
        (["domain/test", "custom/tag"], "Unregistered.*custom/tag"),
    ],
)
def test_experience_requires_exactly_one_registered_address_and_known_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tags: list[str] | None, message: str
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    register_tags(vault, "domain/other")
    project = str(tmp_path / "pybr")
    with pytest.raises(ValueError, match=message):
        refinery_record_experience(project, "Trial", "Test", "completed", "Body", tags=tags)
    assert refinery_search_experiences(project) == []


def test_memory_cannot_clear_or_replace_address_with_unknown_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")
    refinery_record_experience(
        project, "Trial", "Test", "completed", "Body", tags=["domain/test"], experience_id="trial"
    )
    with pytest.raises(ValueError, match="exactly one domain"):
        refinery_record_memory(project, "Rule", "Before", ["trial"])
    created = refinery_record_memory(project, "Rule", "Before", ["trial"], tags=["domain/test"])
    for tags, error in (([], "exactly one"), (["domain/missing"], "Unregistered")):
        with pytest.raises(ValueError, match=error):
            refinery_record_memory(
                project, "Rule", "After", tags=tags, expected_updated_at=str(created["updated_at"])
            )
    match = refinery_search_memory(project, tags=["domain"])[0]
    assert match["summary"] == "Before"
    assert match["address"] == "domain/test"
    assert match["updated_at"] == created["updated_at"]


def test_tag_coverage_distinguishes_unaddressed_records_from_unreadable_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")
    saved = refinery_record_experience(
        project, "Trial", "Test", "completed", "Body", tags=["domain/test"], experience_id="legacy"
    )
    path = vault / saved["path"]
    path.write_text(
        path.read_text(encoding="utf-8").replace("domain/test", "task/old"), encoding="utf-8"
    )
    (vault / "shared/memory/broken.md").write_text("broken", encoding="utf-8")
    listing = refinery_browse_knowledge_tags(project, parent_tag="domain")
    assert listing["tags"][0]["document_count"] == 0
    assert listing["unaddressed_count"] == listing["skipped_count"] == 1
    used = refinery_search_knowledge_tags(project, terms=["task/old"])
    assert used["tags"][0]["defined"] is False
    assert refinery_search_experiences(project)[0]["address"] is None
    assert refinery_get_experience(project, "legacy")["body"] == "Body"
    assert "task/old" in str(refinery_validate()["errors"])
    refinery_record_experience(
        project,
        "Trial",
        "Test",
        "completed",
        "Body",
        experience_id="legacy",
        tags=["domain/test"],
        expected_updated_at=saved["updated_at"],
    )
    assert refinery_browse_knowledge_tags(project)["unaddressed_count"] == 0


def test_incomplete_v2_tree_blocks_writes_without_hiding_documents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")
    refinery_record_experience(
        project, "Trial", "Test", "completed", "Body", tags=["domain/test"], experience_id="trial"
    )
    path = vault / TAG_TAXONOMY
    master = yaml.safe_load(path.read_text(encoding="utf-8"))
    master["tags"]["tech/python/async"] = {"description": "非同期処理"}
    path.write_text(yaml.safe_dump(master), encoding="utf-8")
    assert "Missing parent tags: tech/python" in str(refinery_validate()["errors"])
    assert refinery_search_experiences(project)[0]["address"] is None
    with pytest.raises(ValueError, match="Missing parent tags"):
        refinery_record_memory(project, "Rule", "Summary", ["trial"], tags=["domain/test"])


@pytest.mark.parametrize("gate", ["disabled", "mismatch", "metadata", "link"])
def test_instruction_tools_require_verified_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gate: str
) -> None:
    """Reject opt-out, mismatched vaults and missing registration for both reads and writes."""
    vault = configured_mcp(tmp_path, monkeypatch)
    project = tmp_path / "pybr"
    if gate == "disabled":
        disable_project(project)
    elif gate == "mismatch":
        other = tmp_path / "other-vault"
        init_vault(other)
        set_active_vault(other)
    elif gate == "link":
        (project / ".refinery").symlink_to(tmp_path)
    else:
        (vault / "projects/pybr/project.yaml").write_text("bad: true")
    with pytest.raises(ValueError):
        refinery_review_instructions(str(project))
    with pytest.raises(ValueError):
        refinery_record_instruction_change(
            str(project),
            "update",
            [TargetEdit(target_id="agent", path="AGENTS.md")],
            "change",
            "reason",
            0,
        )
    assert not (vault / "projects/pybr/instructions").exists()


def test_instruction_vault_context_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify one selected project, independent search, and vault-only inspection."""
    vault = configured_mcp(tmp_path, monkeypatch)
    project = str(tmp_path / "pybr")
    context = VaultContext(str(vault), str(read_vault_id(vault)))
    scoped = replace(context, project_id="pybr")
    with pytest.raises(ValueError, match="absolute"):
        refinery_review_instructions("pybr")
    with pytest.raises(ValueError, match="project_id"):
        refinery_list_instruction_targets(None, vault_context=context)
    with pytest.raises(ValueError, match="together"):
        refinery_list_instruction_targets(project, vault_context=scoped)
    with pytest.raises(ValueError, match="vault_id"):
        refinery_review_instructions(None, replace(scoped, vault_id="stale"))
    edit = TargetEdit(target_id="rules", path="AGENTS.md")
    refinery_record_instruction_change(project, "policy", [edit], "new", "reason", 0)
    assert not refinery_search_memory(project)
    assert not refinery_search_experiences(project)
    assert refinery_search_instruction_history(project, terms=["reason"])["history"]
    assert refinery_validate() == {"valid": True, "checked": 3, "errors": []}
    (tmp_path / "pybr").rename(tmp_path / "unavailable")
    assert refinery_review_instructions(None, scoped)["errors"] == []
    assert refinery_get_instruction_change(None, "policy", scoped)["reason"] == "reason"
    path = vault / "projects/pybr/instructions/active.yaml"
    path.write_text(path.read_text().replace("schema_version: 1", "schema_version: 2"))
    result = refinery_validate(context)
    assert not result["valid"] and str(path.relative_to(vault)) in str(result["errors"])
    assert refinery_review_instructions(None, scoped)["errors"]

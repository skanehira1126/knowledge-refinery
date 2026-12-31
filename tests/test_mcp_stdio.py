from __future__ import annotations

from inspect import cleandoc
import json
import os
from pathlib import Path

import anyio
from mcp import ClientSession
from mcp import StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent
import pytest

from knowledge_refinery.config_ops import set_active_vault
from knowledge_refinery.mcp_server import refinery_record_experience
from knowledge_refinery.mcp_server import refinery_record_memory
from knowledge_refinery.vault_ops import init_vault
from knowledge_refinery.vault_ops import setup_project
from tests._support import register_tags


def test_stdio_server_lists_expected_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))
    vault = tmp_path / "vault"
    project = tmp_path / "product"
    project.mkdir()
    init_vault(vault)
    setup_project(project, vault, project_id="product")
    set_active_vault(vault)
    register_tags(vault, "domain/test")
    refinery_record_experience(
        str(project),
        "Test",
        "Search",
        "completed",
        "Result",
        experience_id="trial",
        tags=["domain/test"],
    )
    refinery_record_memory(
        str(project), "Test", "Search", ["trial"], memory_id="principle", tags=["domain/test"]
    )

    async def exercise_server() -> None:
        root = Path(__file__).resolve().parent.parent
        config = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))
        server = config["mcpServers"]["knowledge-refinery"]
        assert isinstance(server["command"], str)
        assert isinstance(server["args"], list)
        parameters = StdioServerParameters(
            command=server["command"],
            args=server["args"],
            cwd=str(root) if server.get("cwd") == "." else server.get("cwd"),
            env={
                **os.environ,
                "REFINERY_CONFIG": str(tmp_path / "config.yaml"),
            },
        )
        async with stdio_client(parameters) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                result = await session.list_tools()
                launch = next(t for t in result.tools if t.name == "refinery_open_sidebar")
                uri = "ui://knowledge-refinery/sidebar-v1.html"
                assert launch.meta == {
                    "ui": {"resourceUri": uri, "visibility": ["app"]},
                    "openai/ui": {"entrypoints": [{"type": "global"}]},
                }
                assert launch.annotations and launch.annotations.readOnlyHint
                assert launch.inputSchema["properties"] == {}
                opened = await session.call_tool(launch.name, {})
                assert not opened.isError and opened.structuredContent
                assert set(opened.structuredContent) == {"version"}
                (resource,) = (
                    await session.read_resource(launch.meta["ui"]["resourceUri"])
                ).contents
                assert resource.mimeType == "text/html;profile=mcp-app"
                assert hasattr(resource, "text") and "Knowledge Refinery" in resource.text
                branch = await session.call_tool(
                    "refinery_browse_knowledge_tags",
                    {"project_path": str(project), "parent_tag": "domain/test"},
                )
                assert not branch.isError and branch.structuredContent
                assert branch.structuredContent["parent"]["document_count"] == 2
                assert branch.structuredContent["tags"] == []
                invalid_approval = await session.call_tool(
                    "refinery_update_tag_description",
                    {
                        "project_path": str(project),
                        "tag": "custom",
                        "description": "Custom tree",
                        "expected_updated_at": branch.structuredContent["taxonomy_updated_at"],
                        "approve_new_root": "yes",
                    },
                )
                assert invalid_approval.isError
                for name in ("refinery_search_experiences", "refinery_search_memory"):
                    args = {"project_path": str(project)}
                    listing = await session.call_tool(name, args)
                    assert not listing.isError and listing.structuredContent
                    assert len(listing.structuredContent["result"]) == 1
                    empty = await session.call_tool(name, {**args, "terms": ["absent-keyword"]})
                    assert not empty.isError and empty.structuredContent == {"result": []}
                    rejected = await session.call_tool(
                        name,
                        {**args, "query": "absent-keyword", "limit": 1, "include_shared": True},
                    )
                    assert rejected.isError and rejected.structuredContent is None
                    message = rejected.content[0]
                    assert isinstance(message, TextContent)
                    assert all(
                        key in message.text
                        for key in ("query", "limit", "include_shared", "terms")
                    )
                    schema = next(t.inputSchema for t in result.tools if t.name == name)
                    assert schema["additionalProperties"] is False
                typo = await session.call_tool(
                    "refinery_record_memory",
                    {
                        "project_path": str(project),
                        "title": "Rule",
                        "summary": "Summary",
                        "source_experiences": ["trial"],
                        "tag": "task/test",
                    },
                )
                assert typo.isError and typo.structuredContent is None
                issues = await session.call_tool("refinery_list_issues", {})
                assert not issues.isError and issues.structuredContent == {"result": []}
                typo = await session.call_tool(
                    "refinery_list_issues", {"project_path": str(project)}
                )
                assert typo.isError
                missing = await session.call_tool("refinery_get_issue", {"issue_id": "absent"})
                assert missing.isError
                status = await session.call_tool(
                    "refinery_vault_status", {"vault_path": str(vault)}
                )
                assert not status.isError and status.structuredContent is not None
                context = status.structuredContent["vault_context"]
                metadata = await session.call_tool(
                    "refinery_get_project_metadata",
                    {"project_path": None, "vault_context": {**context, "project_id": "product"}},
                )
                assert not metadata.isError and metadata.structuredContent is not None
                assert metadata.structuredContent["project_id"] == "product"
                invalid = await session.call_tool(
                    "refinery_search_memory",
                    {
                        "project_path": None,
                        "all_projects": True,
                        "vault_context": {"vault_path": str(vault)},
                    },
                )
                assert invalid.isError

                address = {"project_path": str(project), "target": "PostToolUse/Bash"}
                delivery = {"cwd": str(project), "target": address["target"]}
                body = "注文数の単位は件。"
                saved_context = await session.call_tool(
                    "refinery_update_context", {**address, "body": body}
                )
                assert not saved_context.isError and saved_context.structuredContent is not None
                revision = saved_context.structuredContent["revision"]
                missing_body = await session.call_tool(
                    "refinery_update_context", {**address, "expected_revision": revision}
                )
                assert missing_body.isError
                readback = await session.call_tool("refinery_get_context", address)
                assert (
                    not readback.isError
                    and readback.structuredContent == saved_context.structuredContent
                )
                delivered = await session.call_tool("refinery_deliver_context", delivery)
                expected = {
                    "hookSpecificOutput": {
                        "hookEventName": "PostToolUse",
                        "additionalContext": body,
                    }
                }
                assert not delivered.isError and delivered.structuredContent == expected
                (content,) = delivered.content
                assert isinstance(content, TextContent) and json.loads(content.text) == expected
                cleared = await session.call_tool(
                    "refinery_update_context",
                    {**address, "body": None, "expected_revision": revision},
                )
                assert not cleared.isError and cleared.structuredContent is not None
                assert cleared.structuredContent["revision"] is None
                empty = await session.call_tool("refinery_deliver_context", delivery)
                (empty_content,) = empty.content
                assert not empty.isError and isinstance(empty_content, TextContent)
                assert json.loads(empty_content.text) == {}

                created = await session.call_tool(
                    "refinery_create_handoff",
                    {
                        "project_path": str(project),
                        "title": "Task",
                        "goal": "Fix search",
                        "done_when": "Regression passes",
                        "body": "src/search.py has local changes",
                        "handoff_id": "stdio-task",
                    },
                )
                assert not created.isError and created.structuredContent is not None
                typo = await session.call_tool(
                    "refinery_list_handoffs", {"project_ids": ["other"]}
                )
                assert typo.isError and typo.structuredContent is None
                listed = await session.call_tool("refinery_list_handoffs", {})
                assert not listed.isError and listed.structuredContent is not None
                assert listed.structuredContent["result"] == [
                    {
                        key: value
                        for key, value in created.structuredContent.items()
                        if key != "body"
                    }
                ]
                fetched = await session.call_tool(
                    "refinery_get_handoff",
                    {"project_id": "product", "handoff_id": "stdio-task"},
                )
                assert (
                    not fetched.isError and fetched.structuredContent == created.structuredContent
                )
                archived = await session.call_tool(
                    "refinery_archive_handoff",
                    {
                        "project_path": str(project),
                        "handoff_id": "stdio-task",
                        "expected_updated_at": created.structuredContent["header"]["updated_at"],
                    },
                )
                assert not archived.isError and archived.structuredContent is not None
                deleted = await session.call_tool(
                    "refinery_delete_handoff",
                    {
                        "project_path": str(project),
                        "handoff_id": "stdio-task",
                        "expected_updated_at": archived.structuredContent["header"]["updated_at"],
                    },
                )
                assert not deleted.isError and deleted.structuredContent is not None
                assert deleted.structuredContent["deleted"] is True

        names = {tool.name for tool in result.tools}
        assert names == {
            "refinery_list_issues",
            "refinery_get_issue",
            "refinery_list_contexts",
            "refinery_get_context",
            "refinery_deliver_context",
            "refinery_update_context",
            "refinery_create_handoff",
            "refinery_list_handoffs",
            "refinery_get_handoff",
            "refinery_archive_handoff",
            "refinery_archive_memory",
            "refinery_delete_handoff",
            "refinery_browse_knowledge_tags",
            "refinery_get_experience",
            "refinery_get_memory",
            "refinery_get_project_metadata",
            "refinery_info",
            "refinery_tag_merge_status",
            "refinery_preview_tag_merge",
            "refinery_apply_tag_merge",
            "refinery_undo_tag_merge",
            "refinery_open_sidebar",
            "refinery_sidebar_project_status",
            "refinery_sidebar_tag_inventory",
            "refinery_list_projects",
            "refinery_record_experience",
            "refinery_record_memory",
            "refinery_search_experiences",
            "refinery_search_knowledge_tags",
            "refinery_search_memory",
            "refinery_update_tag_description",
            "refinery_update_project_metadata",
            "refinery_validate",
            "refinery_vault_status",
        }
        descriptions = {tool.name: cleandoc(tool.description or "") for tool in result.tools}
        assert descriptions == {
            "refinery_list_contexts": "projectのhook配信先と現在のrevisionを一覧取得します。",
            "refinery_get_context": (
                "指定したhook配信先の本文とrevisionを取得します。未設定なら両方nullです。"
            ),
            "refinery_deliver_context": (
                "ホストのhookに、現在のrepoで有効な配信先の本文を追加contextとして返します。"
            ),
            "refinery_update_context": (
                "hook本文を保存します。更新・解除は現在のrevisionを指定し、解除時はbodyをnullにします。"
            ),
            "refinery_vault_status": (
                "開いたvaultの絶対パスをactive vaultと照合し、保守用contextを返します。"
            ),
            "refinery_create_handoff": (
                "引き継ぎを新規保存します。旧版を指定した場合は同じ作業の旧版をアーカイブします。"
            ),
            "refinery_list_handoffs": (
                "引き継ぎmetadataを一覧します。"
                "project_id省略時はactive vaultの全projectが対象です。\n\n"
                "既定はactiveのみで本文を含みません。ローカルrepoは不要です。"
            ),
            "refinery_get_handoff": (
                "active vaultからproject_idとhandoff_idで取得します。ローカルrepoは不要です。\n\n"
                "読み込みによる状態変更や削除は行いません。"
            ),
            "refinery_archive_handoff": (
                "確認済みrevisionの引き継ぎをアーカイブし、内容を保持します。"
            ),
            "refinery_delete_handoff": (
                "明示された削除対象として確認済みrevisionのarchived引き継ぎ1件を削除します。"
            ),
            "refinery_browse_knowledge_tags": (
                "指定したタグ自身と直下の子を、定義の有無・説明・利用件数とともに取得します。"
            ),
            "refinery_get_experience": (
                "experience IDまたはproject-id/experience-idを指定してexperienceを取得します。"
            ),
            "refinery_get_memory": (
                "memory IDとscopeを指定してprojectまたはshared memoryを取得します。"
            ),
            "refinery_get_project_metadata": (
                "repositoryまたはvault contextで指定したproject metadataを取得します。"
            ),
            "refinery_tag_merge_status": (
                "処理中または直近のタグ統合の状態と処理IDを取得します。"
            ),
            "refinery_preview_tag_merge": (
                "中央vaultで同じ分類の末端タグの統合差分と停止理由を確認します。"
            ),
            "refinery_apply_tag_merge": (
                "利用者が確認したタグ統合を、辞書と参照が一致する場合だけ適用します。"
            ),
            "refinery_undo_tag_merge": (
                "指定した直近のタグ統合を戻すか、中断した処理を復旧します。"
            ),
            "refinery_open_sidebar": "Knowledge Refineryのサイドバーを開きます。",
            "refinery_sidebar_tag_inventory": (
                "棚卸し用に指定範囲の全階層のタグと件数を一度に取得します。"
            ),
            "refinery_sidebar_project_status": (
                "絶対パスで指定したrepoの連携状態とproject IDをサイドバーに返します。"
            ),
            "refinery_info": (
                "MCP packageと文書schemaのversionを返し、CLIとのずれを確認できるようにします。"
            ),
            "refinery_list_projects": (
                "active vaultに登録されたprojectの識別・検索用metadataを一覧取得します。"
            ),
            "refinery_list_issues": (
                "active vaultのissueをproject ID・状態・タグで絞り込み、更新順に一覧取得します。"
            ),
            "refinery_get_issue": "issue IDで本文・完了条件・更新履歴・revisionを取得します。",
            "refinery_record_experience": (
                "experienceを保存します。登録済みのdomain配下1件をtagsに含め、更新時の省略は保持します。"
            ),
            "refinery_record_memory": (
                "memoryを保存します。登録済みのdomain配下1件をtagsに含め、更新時の省略は保持します。"
            ),
            "refinery_archive_memory": (
                "確認済みrevisionのmemoryを通常検索から外し、理由と任意の後継参照を旧側に保存します。"
            ),
            "refinery_search_experiences": (
                "experienceを新しい順に検索します。project_idsとall_projectsは併用できません。"
            ),
            "refinery_search_knowledge_tags": (
                "Knowledge tagのpathと説明をAND条件の語句で検索し、利用件数も取得します。"
            ),
            "refinery_search_memory": (
                "現役のproject/shared memoryを更新順に検索します。"
                "include_archivedで過去分も含めます。"
            ),
            "refinery_update_project_metadata": (
                "project metadataを部分更新します。省略fieldは保持し、"
                "空listは対象listを消去します。"
            ),
            "refinery_update_tag_description": (
                "タグを親から順に登録します。新しい最上位タグのみ明示承認後にapprove_new_rootを指定します。"
            ),
            "refinery_validate": (
                "active vaultのtaxonomy、project metadata、experience、memory、handoffを"
                "検証します。"
            ),
        }
        record_experience = next(
            tool for tool in result.tools if tool.name == "refinery_record_experience"
        )
        assert "expected_updated_at" in record_experience.inputSchema["properties"]
        assert "expected_updated_at" not in record_experience.inputSchema.get("required", [])
        assert record_experience.inputSchema["properties"]["status"]["enum"] == [
            "completed",
            "inconclusive",
            "abandoned",
            "superseded",
        ]
        assert "clear_confidence" in record_experience.inputSchema["properties"]
        update_metadata = next(
            tool for tool in result.tools if tool.name == "refinery_update_project_metadata"
        )
        assert "expected_updated_at" in update_metadata.inputSchema.get("required", [])
        assert "name" not in update_metadata.inputSchema.get("required", [])
        assert "tags" not in update_metadata.inputSchema.get("required", [])
        browse_tags = next(
            tool for tool in result.tools if tool.name == "refinery_browse_knowledge_tags"
        )
        assert "project_path" in browse_tags.inputSchema.get("required", [])
        assert "parent_tag" not in browse_tags.inputSchema.get("required", [])
        search_tags = next(
            tool for tool in result.tools if tool.name == "refinery_search_knowledge_tags"
        )
        assert "terms" in search_tags.inputSchema.get("required", [])
        update_tag = next(
            tool for tool in result.tools if tool.name == "refinery_update_tag_description"
        )
        assert update_tag.inputSchema["properties"]["approve_new_root"]["default"] is False
        assert "expected_updated_at" not in update_tag.inputSchema.get("required", [])
        for name in ("refinery_archive_handoff", "refinery_delete_handoff"):
            tool = next(tool for tool in result.tools if tool.name == name)
            assert set(tool.inputSchema["required"]) == {
                "project_path",
                "handoff_id",
                "expected_updated_at",
            }

    anyio.run(exercise_server)

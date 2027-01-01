"""Expose validated Knowledge Refinery domain operations through local stdio MCP."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from importlib.resources import files
from pathlib import Path
from typing import Any
from typing import Literal
from typing import TypeVar

from mcp.server.fastmcp import FastMCP
from mcp.types import ContentBlock
from mcp.types import Tool
from mcp.types import ToolAnnotations

from knowledge_refinery import get_version
from knowledge_refinery import instruction_ops
from knowledge_refinery.config_ops import get_active_vault
from knowledge_refinery.context_ops import ContextEntry
from knowledge_refinery.context_ops import ContextSummary
from knowledge_refinery.context_ops import context_targets
from knowledge_refinery.context_ops import list_contexts
from knowledge_refinery.context_ops import read_context
from knowledge_refinery.context_ops import update_context
from knowledge_refinery.errors import RefineryCliError
from knowledge_refinery.experience_ops import SearchFilters
from knowledge_refinery.experience_ops import archive_memory_at
from knowledge_refinery.experience_ops import iter_knowledge_paths
from knowledge_refinery.experience_ops import parse_datetime_filter
from knowledge_refinery.experience_ops import read_experience_at
from knowledge_refinery.experience_ops import read_knowledge_document
from knowledge_refinery.experience_ops import read_memory_at
from knowledge_refinery.experience_ops import record_experience_at
from knowledge_refinery.experience_ops import record_memory_at
from knowledge_refinery.experience_ops import search_documents_at
from knowledge_refinery.experience_ops import validate_experience_references
from knowledge_refinery.experience_ops import validate_memory_source_references
from knowledge_refinery.experience_ops import validate_memory_successor
from knowledge_refinery.handoff_ops import HANDOFF_SCHEMA_VERSION
from knowledge_refinery.handoff_ops import archive_handoff_at
from knowledge_refinery.handoff_ops import create_handoff_at
from knowledge_refinery.handoff_ops import delete_handoff_at
from knowledge_refinery.handoff_ops import list_handoffs_at
from knowledge_refinery.handoff_ops import read_handoff_at
from knowledge_refinery.handoff_ops import validate_handoffs_at
from knowledge_refinery.instruction_schema import INSTRUCTION_SCHEMA_VERSION
from knowledge_refinery.instruction_schema import RecordRequest
from knowledge_refinery.instruction_schema import Revision
from knowledge_refinery.instruction_schema import TargetEdit
from knowledge_refinery.instruction_store import InstructionStore
from knowledge_refinery.instruction_store import validate_instructions_at
from knowledge_refinery.issue_ops import IssueStatus
from knowledge_refinery.issue_ops import get_issue
from knowledge_refinery.issue_ops import list_issue_summaries
from knowledge_refinery.tag_merge import apply_tag_merge
from knowledge_refinery.tag_merge import preview_tag_merge
from knowledge_refinery.tag_merge import tag_merge_status
from knowledge_refinery.tag_merge import undo_tag_merge
from knowledge_refinery.tag_ops import TAG_TAXONOMY
from knowledge_refinery.tag_ops import TAG_TAXONOMY_SCHEMA_VERSION
from knowledge_refinery.tag_ops import TagBrowseResult
from knowledge_refinery.tag_ops import TagSearchResult
from knowledge_refinery.tag_ops import browse_knowledge_tags
from knowledge_refinery.tag_ops import inventory_knowledge_tags
from knowledge_refinery.tag_ops import search_knowledge_tags
from knowledge_refinery.tag_ops import update_tag_description
from knowledge_refinery.tag_taxonomy import TagTaxonomy
from knowledge_refinery.tag_taxonomy import read_tag_taxonomy
from knowledge_refinery.vault_ops import PROJECT_METADATA
from knowledge_refinery.vault_ops import PROJECT_METADATA_SCHEMA_VERSION
from knowledge_refinery.vault_ops import VaultContext
from knowledge_refinery.vault_ops import context_from_vault
from knowledge_refinery.vault_ops import find_project_root
from knowledge_refinery.vault_ops import inspect_maintenance_vault
from knowledge_refinery.vault_ops import inspect_project
from knowledge_refinery.vault_ops import list_project_metadata
from knowledge_refinery.vault_ops import read_project_config
from knowledge_refinery.vault_ops import read_project_metadata
from knowledge_refinery.vault_ops import read_vault_id
from knowledge_refinery.vault_ops import resolve_project_context
from knowledge_refinery.vault_ops import resolve_registered_project_id
from knowledge_refinery.vault_ops import update_project_metadata
from knowledge_refinery.vault_ops import validate_maintenance_context


SIDEBAR_URI = "ui://knowledge-refinery/sidebar-v1.html"
_APP_ONLY = {"ui": {"visibility": ["app"]}}
_READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


_ARGUMENT_HINTS = {
    "refinery_list_instruction_targets": "Check the instruction tool schema.",
    "refinery_get_instruction_policy": "Check the instruction tool schema.",
    "refinery_search_instruction_history": "Check the instruction tool schema.",
    "refinery_get_instruction_change": "Check the instruction tool schema.",
    "refinery_record_instruction_change": "Check the instruction tool schema.",
    "refinery_review_instructions": "Check the instruction tool schema.",
    "refinery_compact_instruction_history": "Check the instruction tool schema.",
    "refinery_retire_instruction_target": "Check the instruction tool schema.",
    "refinery_tag_merge_status": "Use project_path: null and a vault-wide maintenance context.",
    "refinery_preview_tag_merge": "Use project_path: null and a vault-wide maintenance context.",
    "refinery_apply_tag_merge": "Use project_path: null and a vault-wide maintenance context.",
    "refinery_undo_tag_merge": "Use project_path: null and a vault-wide maintenance context.",
    "refinery_open_sidebar": "Launch the sidebar with no arguments.",
    "refinery_sidebar_tag_inventory": "Use all_projects to select the vault-wide scope.",
    "refinery_sidebar_project_status": "Use an absolute project_path.",
    "refinery_search_experiences": 'Use terms=["word"] for text search.',
    "refinery_search_memory": 'Use terms=["word"] for text and scopes=["project", "shared"].',
    "refinery_list_issues": "Use project_id, status or tag to filter issues.",
    "refinery_list_handoffs": "Use project_id to select a project.",
    "refinery_update_tag_description": "Use approve_new_root only with explicit user approval.",
    "refinery_record_experience": "Use tags for the list of knowledge tags.",
    "refinery_record_memory": "Use tags for the list of knowledge tags.",
}


class _RefineryMCP(FastMCP):
    """Reject unknown arguments before FastMCP can silently drop filters or fields."""

    async def list_tools(self) -> list[Tool]:
        """Advertise the closed input schemas for checked tools."""
        tools = await super().list_tools()
        for tool in tools:
            if tool.name in _ARGUMENT_HINTS:
                tool.inputSchema["additionalProperties"] = False
        return tools

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> Sequence[ContentBlock] | dict[str, Any]:
        """Validate argument names against the same registered schema used for discovery."""
        if name in _ARGUMENT_HINTS:
            tool = self._tool_manager.get_tool(name)
            assert tool is not None
            unknown = arguments.keys() - tool.parameters["properties"].keys()
            if unknown:
                raise ValueError(
                    f"Unknown arguments: {', '.join(sorted(unknown))}. {_ARGUMENT_HINTS[name]}"
                )
        if name == "refinery_update_tag_description" and not isinstance(
            arguments.get("approve_new_root", False), bool
        ):
            raise ValueError("approve_new_root must be a boolean")
        return await super().call_tool(name, arguments)


mcp = _RefineryMCP(
    "knowledge-refinery",
    instructions=(
        "ローカルの中央refinery vaultから開発経験と再利用可能なmemoryを検索・記録します。"
        "project単位のtoolには現在のrepository pathを渡してください。serverは"
        ".refinery.yamlと中央project metadataを検証し、連携が無効または不正な"
        "repositoryを拒否します。"
        "vaultを直接開いた明示的な保守ではrefinery_vault_statusでvault_contextを取得し、"
        "knowledge/metadata/tagとhook本文の管理toolsへproject_path: nullと共に渡します。"
        "両contextは併用不可です。"
        "vault_contextはrepoのopt-out失敗時の自動代替に使わないでください。"
        "project対象の更新ではvault_context.project_idを明示します。"
        "shared memoryの新規作成・昇格とexperience・memoryの削除には明示承認が必要です。"
        "通常repoではcurrent projectとshared memoryを先に検索し、"
        "必要な場合だけselected projectsまたは"
        "vault全体へ広げてください。経験・原則のtagsは登録済みのdomain配下1件と任意の補助タグです。"
        "新しい最上位タグの追加には利用者の明示承認が必要です。"
        "LLM向けファイルの方針と変更理由はinstruction専用toolsで管理します。"
        "廃止・統合時の原文削除はvault Gitで復元可能な場合のみ自動で行えます。"
        "handoffは明示された引き継ぎ操作専用です。通常のknowledge検索・記録には含めません。"
        "handoffの一覧・取得はproject_idによるactive vaultの参照で、repository pathは不要です。"
        "一覧でproject_idを省略すると全projectを対象にします。"
        "issueはactive vaultで一覧・ID取得でき、project_idは一覧の絞り込みに使います。"
    ),
)

ExperienceStatus = Literal["completed", "inconclusive", "abandoned", "superseded"]
Confidence = Literal["low", "medium", "high"]
MemoryScope = Literal["project", "shared"]
EvidenceType = Literal["file", "git", "mlflow", "url", "external"]
StringValue = TypeVar("StringValue", bound=str)


def _list(value: Sequence[StringValue] | None) -> list[StringValue]:
    return list(value or [])


def _knowledge_project_id(
    vault: Path,
    project_path: str | None,
    vault_context: VaultContext | None,
    *,
    require_project: bool = False,
) -> str | None:
    if vault_context is None:
        if project_path is None:
            raise ValueError("Specify project_path or an explicit vault_context")
        return resolve_registered_project_id(Path(project_path), vault)
    if project_path is not None:
        raise ValueError("project_path and vault_context cannot be used together")
    validate_maintenance_context(vault, vault_context)
    if require_project and vault_context.project_id is None:
        raise ValueError("This operation requires vault_context.project_id")
    return vault_context.project_id


def _administrative_vault(vault_context: VaultContext | None) -> Path:
    vault = get_active_vault()
    if vault_context is not None:
        validate_maintenance_context(vault, vault_context)
    return vault


@mcp.tool(
    title="Knowledge Refinery",
    annotations=_READ_ONLY,
    meta={
        "ui": {"resourceUri": SIDEBAR_URI, "visibility": ["app"]},
        "openai/ui": {"entrypoints": [{"type": "global"}]},
    },
)
def refinery_open_sidebar() -> dict[str, str]:
    """Knowledge Refineryのサイドバーを開きます。"""
    return {"version": get_version()}


@mcp.resource(SIDEBAR_URI, mime_type="text/html;profile=mcp-app")
def sidebar_html() -> str:
    """Return the self-contained sidebar installed with this server."""
    return files("knowledge_refinery").joinpath("data/sidebar/index.html").read_text("utf-8")


@mcp.tool(annotations=_READ_ONLY, meta=_APP_ONLY)
def refinery_sidebar_project_status(project_path: str) -> dict[str, object]:
    """絶対パスで指定したrepoの連携状態とproject IDをサイドバーに返します。"""
    project = Path(project_path)
    if not project.is_absolute():
        raise ValueError("project_path must be an absolute repository root path")
    status = inspect_project(project, get_active_vault())
    return {
        "ready": status.ready,
        "enabled": status.enabled,
        "vault_match": status.vault_match,
        "project_id": status.project_id,
        "active_vault_id": status.active_vault_id,
    }


@mcp.tool(annotations=_READ_ONLY)
def refinery_vault_status(vault_path: str) -> dict[str, object]:
    """開いたvaultの絶対パスをactive vaultと照合し、保守用contextを返します。"""
    context = inspect_maintenance_vault(Path(vault_path), get_active_vault())
    return {"ready": True, "version": get_version(), "vault_context": asdict(context)}


def _entry(entry: Any, vault: Path) -> dict[str, object]:
    return {
        "project_id": None if entry.scope == "shared" else entry.project_id,
        "id": entry.document_id,
        "title": entry.title,
        "kind": entry.kind,
        "summary": entry.summary,
        "status": entry.status,
        "scope": entry.scope,
        "confidence": entry.confidence,
        "tags": list(entry.tags),
        "address": entry.address,
        "recorded_at": entry.recorded_at,
        "updated_at": entry.updated_at,
        "path": str(entry.path.relative_to(vault)),
    }


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def refinery_list_issues(
    project_id: str | None = None,
    status: IssueStatus | None = None,
    tag: str | None = None,
) -> list[dict[str, object]]:
    """active vaultのissueをproject ID・状態・タグで絞り込み、更新順に一覧取得します。"""
    return list_issue_summaries(get_active_vault(), project=project_id, status=status, tag=tag)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def refinery_get_issue(issue_id: str) -> dict[str, object]:
    """issue IDで本文・完了条件・更新履歴・revisionを取得します。"""
    return dict(get_issue(get_active_vault(), issue_id))


@mcp.tool(annotations=_READ_ONLY)
def refinery_list_projects(vault_context: VaultContext | None = None) -> list[dict[str, object]]:
    """active vaultに登録されたprojectの識別・検索用metadataを一覧取得します。"""
    vault = _administrative_vault(vault_context)
    return [metadata.as_dict() for metadata in list_project_metadata(vault)]


@mcp.tool(annotations=_READ_ONLY)
def refinery_get_project_metadata(
    project_path: str | None, vault_context: VaultContext | None = None
) -> dict[str, object]:
    """repositoryまたはvault contextで指定したproject metadataを取得します。"""
    vault = get_active_vault()
    project_id = _knowledge_project_id(vault, project_path, vault_context, require_project=True)
    assert project_id is not None
    return read_project_metadata(vault, project_id).as_dict()


@mcp.tool()
def refinery_update_project_metadata(
    project_path: str | None,
    expected_updated_at: str,
    name: str | None = None,
    summary: str | None = None,
    tags: list[str] | None = None,
    technologies: list[str] | None = None,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """project metadataを部分更新します。省略fieldは保持し、空listは対象listを消去します。"""
    vault = get_active_vault()
    project_id = _knowledge_project_id(vault, project_path, vault_context, require_project=True)
    assert project_id is not None
    return update_project_metadata(
        vault,
        project_id,
        expected_updated_at=expected_updated_at,
        name=name,
        summary=summary,
        tags=tags,
        technologies=technologies,
    ).as_dict()


def _hook_context_store(project_path: str | None, vault_context: VaultContext | None) -> Path:
    vault = get_active_vault()
    project_id = _knowledge_project_id(vault, project_path, vault_context, require_project=True)
    assert project_id is not None
    return context_from_vault(vault, project_id).project_store


@mcp.tool()
def refinery_list_contexts(
    project_path: str | None, vault_context: VaultContext | None = None
) -> list[ContextSummary]:
    """projectのhook配信先と現在のrevisionを一覧取得します。"""
    return list_contexts(_hook_context_store(project_path, vault_context))


@mcp.tool()
def refinery_get_context(
    project_path: str | None, target: str, vault_context: VaultContext | None = None
) -> ContextEntry:
    """指定したhook配信先の本文とrevisionを取得します。未設定なら両方nullです。"""
    return read_context(_hook_context_store(project_path, vault_context), target)


@mcp.tool()
def refinery_deliver_context(cwd: str, target: str) -> dict[str, object]:
    """ホストのhookに、現在のrepoで有効な配信先の本文を追加contextとして返します。"""
    if target not in context_targets():
        return {}
    if not Path(cwd).is_absolute():
        raise ValueError("Expected an absolute cwd in hook input")
    root = find_project_root(Path(cwd))
    if root is None or not read_project_config(root, include_binding=False).enabled:
        return {}
    vault = get_active_vault()
    project = resolve_project_context(root, vault)
    body = read_context(project.project_store, target)["body"]
    if not body or not body.strip():
        return {}
    read_project_metadata(vault, project.project_id)
    event = target.partition("/")[0]
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": body}}


@mcp.tool()
def refinery_update_context(
    project_path: str | None,
    target: str,
    body: str | None,
    expected_revision: str | None = None,
    vault_context: VaultContext | None = None,
) -> ContextEntry:
    """hook本文を保存します。更新・解除は現在のrevisionを指定し、解除時はbodyをnullにします。"""
    return update_context(
        _hook_context_store(project_path, vault_context),
        target,
        body,
        expected_revision=expected_revision,
    )


@mcp.tool(annotations=_READ_ONLY)
def refinery_info() -> dict[str, object]:
    """MCP packageと文書schemaのversionを返し、CLIとのずれを確認できるようにします。"""
    try:
        active_vault_id = read_vault_id(get_active_vault())
    except (OSError, ValueError):
        active_vault_id = None
    return {
        "version": get_version(),
        "schema_version": 2,
        "project_metadata_schema_version": PROJECT_METADATA_SCHEMA_VERSION,
        "tag_taxonomy_schema_version": TAG_TAXONOMY_SCHEMA_VERSION,
        "handoff_schema_version": HANDOFF_SCHEMA_VERSION,
        "instruction_schema_version": INSTRUCTION_SCHEMA_VERSION,
        "active_vault_id": active_vault_id,
    }


@mcp.tool(annotations=_READ_ONLY)
def refinery_browse_knowledge_tags(
    project_path: str | None,
    parent_tag: str | None = None,
    all_projects: bool = False,
    vault_context: VaultContext | None = None,
) -> TagBrowseResult:
    """指定したタグ自身と直下の子を、定義の有無・説明・利用件数とともに取得します。"""
    vault = get_active_vault()
    project_id = _knowledge_project_id(vault, project_path, vault_context)
    return browse_knowledge_tags(
        vault,
        project_id,
        parent_tag=parent_tag,
        all_projects=all_projects,
    )


@mcp.tool(annotations=_READ_ONLY)
def refinery_search_knowledge_tags(
    project_path: str | None,
    terms: list[str],
    all_projects: bool = False,
    vault_context: VaultContext | None = None,
) -> TagSearchResult:
    """Knowledge tagのpathと説明をAND条件の語句で検索し、利用件数も取得します。"""
    vault = get_active_vault()
    project_id = _knowledge_project_id(vault, project_path, vault_context)
    return search_knowledge_tags(
        vault,
        project_id,
        terms=terms,
        all_projects=all_projects,
    )


@mcp.tool(annotations=_READ_ONLY, meta=_APP_ONLY)
def refinery_sidebar_tag_inventory(
    project_path: str | None,
    all_projects: bool = False,
    vault_context: VaultContext | None = None,
) -> TagSearchResult:
    """棚卸し用に指定範囲の全階層のタグと件数を一度に取得します。"""
    vault = get_active_vault()
    project_id = _knowledge_project_id(vault, project_path, vault_context)
    return inventory_knowledge_tags(vault, project_id, all_projects=all_projects)


def _merge_vault(project_path: str | None, context: VaultContext) -> Path:
    """Require a verified vault-wide context; repository and project scopes are invalid."""
    if project_path is not None or context.project_id is not None:
        raise ValueError("Tag merge requires vault-wide maintenance")
    return _administrative_vault(context)


@mcp.tool(annotations=_READ_ONLY, meta=_APP_ONLY)
def refinery_tag_merge_status(
    project_path: str | None, vault_context: VaultContext
) -> dict[str, object]:
    """処理中または直近のタグ統合の状態と処理IDを取得します。"""
    return tag_merge_status(_merge_vault(project_path, vault_context))


@mcp.tool(annotations=_READ_ONLY, meta=_APP_ONLY)
def refinery_preview_tag_merge(
    project_path: str | None,
    vault_context: VaultContext,
    source_tag: str,
    target_tag: str,
) -> dict[str, object]:
    """中央vaultで同じ分類の末端タグの統合差分と停止理由を確認します。"""
    vault = _merge_vault(project_path, vault_context)
    return preview_tag_merge(vault, vault_context, source_tag, target_tag)


@mcp.tool(meta=_APP_ONLY)
def refinery_apply_tag_merge(
    project_path: str | None,
    vault_context: VaultContext,
    source_tag: str,
    target_tag: str,
    confirmation_id: str,
) -> dict[str, object]:
    """利用者が確認したタグ統合を、辞書と参照が一致する場合だけ適用します。"""
    vault = _merge_vault(project_path, vault_context)
    return apply_tag_merge(
        vault,
        vault_context,
        source_tag,
        target_tag,
        confirmation_id,
        lambda: refinery_validate(vault_context),
    )


@mcp.tool(meta=_APP_ONLY)
def refinery_undo_tag_merge(
    project_path: str | None,
    vault_context: VaultContext,
    operation_id: str,
) -> dict[str, object]:
    """指定した直近のタグ統合を戻すか、中断した処理を復旧します。"""
    vault = _merge_vault(project_path, vault_context)
    return undo_tag_merge(
        vault, vault_context, operation_id, lambda: refinery_validate(vault_context)
    )


@mcp.tool()
def refinery_update_tag_description(
    project_path: str | None,
    tag: str,
    description: str,
    expected_updated_at: str | None = None,
    vault_context: VaultContext | None = None,
    approve_new_root: bool = False,
) -> dict[str, object]:
    """タグを親から順に登録します。新しい最上位タグのみ明示承認後にapprove_new_rootを指定します。"""
    vault = get_active_vault()
    _knowledge_project_id(vault, project_path, vault_context)
    taxonomy = update_tag_description(
        vault,
        tag=tag,
        description=description,
        expected_updated_at=expected_updated_at,
        approve_new_root=approve_new_root,
    )
    return {
        "tag": tag,
        "description": taxonomy.descriptions[tag],
        "taxonomy_updated_at": taxonomy.updated_at,
        "taxonomy_schema_version": taxonomy.schema_version,
    }


@mcp.tool(annotations=_READ_ONLY)
def refinery_search_experiences(
    project_path: str | None,
    terms: list[str] | None = None,
    project_ids: list[str] | None = None,
    tags: list[str] | None = None,
    statuses: list[ExperienceStatus] | None = None,
    experience_ids: list[str] | None = None,
    related_experiences: list[str] | None = None,
    evidence_types: list[EvidenceType] | None = None,
    confidences: list[Confidence] | None = None,
    recorded_from: str | None = None,
    recorded_to: str | None = None,
    all_projects: bool = False,
    vault_context: VaultContext | None = None,
) -> list[dict[str, object]]:
    """experienceを新しい順に検索します。project_idsとall_projectsは併用できません。"""
    vault = get_active_vault()
    project_id = _knowledge_project_id(vault, project_path, vault_context)
    filters = SearchFilters(
        document_ids=tuple(_list(experience_ids)),
        related_experiences=tuple(_list(related_experiences)),
        evidence_types=tuple(_list(evidence_types)),
        confidences=tuple(_list(confidences)),
        recorded_from=(
            parse_datetime_filter(recorded_from, end_of_day=False) if recorded_from else None
        ),
        recorded_to=(parse_datetime_filter(recorded_to, end_of_day=True) if recorded_to else None),
    )
    entries = search_documents_at(
        vault,
        project_id,
        kind="experiences",
        terms=_list(terms),
        project_ids=_list(project_ids),
        tags=_list(tags),
        statuses=_list(statuses),
        all_projects=all_projects,
        filters=filters,
    )
    return [_entry(entry, vault) for entry in entries]


@mcp.tool(annotations=_READ_ONLY)
def refinery_get_experience(
    project_path: str | None, source: str, vault_context: VaultContext | None = None
) -> dict[str, object]:
    """experience IDまたはproject-id/experience-idを指定してexperienceを取得します。"""
    vault = get_active_vault()
    current_project_id = _knowledge_project_id(vault, project_path, vault_context)
    source_project_id, separator, experience_id = source.partition("/")
    if not separator:
        if current_project_id is None:
            raise ValueError("Vault experience get requires project-id/experience-id")
        source_project_id = current_project_id
        experience_id = source
    elif not source_project_id or not experience_id or "/" in experience_id:
        raise ValueError("source must use experience-id or project-id/experience-id")
    path, header, body = read_experience_at(vault, source_project_id, experience_id)
    return {"header": header, "body": body, "path": str(path.relative_to(vault))}


@mcp.tool()
def refinery_record_experience(
    project_path: str | None,
    title: str,
    purpose: str,
    status: ExperienceStatus,
    body: str,
    evidence: list[dict[str, str]] | None = None,
    tags: list[str] | None = None,
    related_experiences: list[str] | None = None,
    supersedes: list[str] | None = None,
    confidence: Confidence | None = None,
    experience_id: str | None = None,
    expected_updated_at: str | None = None,
    clear_confidence: bool = False,
    vault_context: VaultContext | None = None,
) -> dict[str, str]:
    """experienceを保存します。登録済みのdomain配下1件をtagsに含め、更新時の省略は保持します。"""
    vault = get_active_vault()
    project_id = _knowledge_project_id(vault, project_path, vault_context, require_project=True)
    assert project_id is not None
    path, header = record_experience_at(
        vault,
        project_id,
        title=title,
        purpose=purpose,
        status=status,
        experience_id=experience_id,
        filename=None,
        tags=tags,
        evidence=evidence,
        related_experiences=related_experiences,
        supersedes=supersedes,
        confidence=confidence,
        body=body,
        expected_updated_at=expected_updated_at,
        clear_confidence=clear_confidence,
    )
    return {
        "experience_id": str(header["experience_id"]),
        "project_id": str(header["project_id"]),
        "kind": "experience",
        "updated_at": str(header["updated_at"]),
        "path": str(path.relative_to(vault)),
    }


@mcp.tool(annotations=_READ_ONLY)
def refinery_search_memory(
    project_path: str | None,
    terms: list[str] | None = None,
    project_ids: list[str] | None = None,
    tags: list[str] | None = None,
    memory_ids: list[str] | None = None,
    source_experiences: list[str] | None = None,
    scopes: list[MemoryScope] | None = None,
    confidences: list[Confidence] | None = None,
    all_projects: bool = False,
    vault_context: VaultContext | None = None,
    include_archived: bool = False,
) -> list[dict[str, object]]:
    """現役のproject/shared memoryを更新順に検索します。include_archivedで過去分も含めます。"""
    vault = get_active_vault()
    project_id = _knowledge_project_id(vault, project_path, vault_context)
    entries = search_documents_at(
        vault,
        project_id,
        kind="memory",
        terms=_list(terms),
        project_ids=_list(project_ids),
        tags=_list(tags),
        statuses=[],
        all_projects=all_projects,
        filters=SearchFilters(
            document_ids=tuple(_list(memory_ids)),
            source_experiences=tuple(_list(source_experiences)),
            scopes=tuple(_list(scopes)),
            confidences=tuple(_list(confidences)),
            include_archived=include_archived,
        ),
    )
    return [_entry(entry, vault) for entry in entries]


@mcp.tool(annotations=_READ_ONLY)
def refinery_get_memory(
    project_path: str | None,
    memory_id: str,
    scope: MemoryScope = "project",
    project_id: str | None = None,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """memory IDとscopeを指定してprojectまたはshared memoryを取得します。"""
    vault = get_active_vault()
    current_project_id = _knowledge_project_id(vault, project_path, vault_context)
    path, header, body = read_memory_at(
        vault,
        current_project_id,
        memory_id,
        scope=scope,
        project_id=project_id,
    )
    return {"header": header, "body": body, "path": str(path.relative_to(vault))}


@mcp.tool()
def refinery_record_memory(
    project_path: str | None,
    title: str,
    summary: str,
    source_experiences: list[str] | None = None,
    body: str | None = None,
    tags: list[str] | None = None,
    confidence: Confidence | None = None,
    shared: bool = False,
    memory_id: str | None = None,
    expected_updated_at: str | None = None,
    clear_confidence: bool = False,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """memoryを保存します。登録済みのdomain配下1件をtagsに含め、更新時の省略は保持します。"""
    vault = get_active_vault()
    project_id = _knowledge_project_id(vault, project_path, vault_context)
    path, header = record_memory_at(
        vault,
        project_id,
        title=title,
        summary=summary,
        memory_id=memory_id,
        filename=None,
        tags=tags,
        source_experiences=source_experiences,
        shared=shared,
        confidence=confidence,
        body=body,
        expected_updated_at=expected_updated_at,
        clear_confidence=clear_confidence,
    )
    return {
        "memory_id": str(header["memory_id"]),
        "scope": str(header["scope"]),
        "project_id": header.get("project_id"),
        "updated_at": str(header["updated_at"]),
        "path": str(path.relative_to(vault)),
    }


@mcp.tool()
def refinery_archive_memory(
    project_path: str | None,
    memory_id: str,
    reason: str,
    expected_updated_at: str,
    superseded_by: str | None = None,
    shared: bool = False,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """確認済みrevisionのmemoryを通常検索から外し、理由と任意の後継参照を旧側に保存します。"""
    vault = get_active_vault()
    project_id = _knowledge_project_id(
        vault, project_path, vault_context, require_project=not shared
    )
    return archive_memory_at(
        vault,
        project_id,
        memory_id,
        shared=shared,
        reason=reason,
        expected_updated_at=expected_updated_at,
        superseded_by=superseded_by,
    )


@mcp.tool()
def refinery_create_handoff(
    project_path: str,
    title: str,
    goal: str,
    done_when: str,
    body: str,
    handoff_id: str | None = None,
    task_id: str | None = None,
    supersedes: str | None = None,
    expected_updated_at: str | None = None,
) -> dict[str, object]:
    """引き継ぎを新規保存します。旧版を指定した場合は同じ作業の旧版をアーカイブします。"""
    vault = get_active_vault()
    project_id = resolve_registered_project_id(Path(project_path), vault)
    return create_handoff_at(
        vault,
        project_id,
        title=title,
        goal=goal,
        done_when=done_when,
        body=body,
        handoff_id=handoff_id,
        task_id=task_id,
        supersedes=supersedes,
        expected_updated_at=expected_updated_at,
    ).as_dict(vault)


@mcp.tool(annotations=_READ_ONLY)
def refinery_list_handoffs(
    project_id: str | None = None,
    include_archived: bool = False,
    task_id: str | None = None,
    archived_before: str | None = None,
) -> list[dict[str, object]]:
    """引き継ぎmetadataを一覧します。project_id省略時はactive vaultの全projectが対象です。

    既定はactiveのみで本文を含みません。ローカルrepoは不要です。
    """
    vault = get_active_vault()
    return [
        record.as_dict(vault, include_body=False)
        for record in list_handoffs_at(
            vault,
            project_id,
            include_archived=include_archived,
            task_id=task_id,
            archived_before=archived_before,
        )
    ]


@mcp.tool(annotations=_READ_ONLY)
def refinery_get_handoff(project_id: str, handoff_id: str) -> dict[str, object]:
    """active vaultからproject_idとhandoff_idで取得します。ローカルrepoは不要です。

    読み込みによる状態変更や削除は行いません。
    """
    vault = get_active_vault()
    return read_handoff_at(vault, project_id, handoff_id).as_dict(vault)


@mcp.tool()
def refinery_archive_handoff(
    project_path: str,
    handoff_id: str,
    expected_updated_at: str,
) -> dict[str, object]:
    """確認済みrevisionの引き継ぎをアーカイブし、内容を保持します。"""
    vault = get_active_vault()
    project_id = resolve_registered_project_id(Path(project_path), vault)
    return archive_handoff_at(
        vault,
        project_id,
        handoff_id,
        expected_updated_at=expected_updated_at,
    ).as_dict(vault)


@mcp.tool()
def refinery_delete_handoff(
    project_path: str,
    handoff_id: str,
    expected_updated_at: str,
) -> dict[str, object]:
    """明示された削除対象として確認済みrevisionのarchived引き継ぎ1件を削除します。"""
    vault = get_active_vault()
    project_id = resolve_registered_project_id(Path(project_path), vault)
    return delete_handoff_at(
        vault,
        project_id,
        handoff_id,
        expected_updated_at=expected_updated_at,
    )


def _validated_taxonomy(vault: Path, errors: list[dict[str, str]]) -> TagTaxonomy | None:
    try:
        taxonomy = read_tag_taxonomy(vault)
        taxonomy.require_current()
    except (OSError, ValueError) as error:
        errors.append({"path": TAG_TAXONOMY, "error": str(error)})
        return None
    if taxonomy.updated_at is None:
        errors.append({"path": TAG_TAXONOMY, "error": "Missing tag master. Run vault init."})
    return taxonomy


def _instruction_store(
    project_path: str | None, vault_context: VaultContext | None
) -> InstructionStore:
    """Require one verified project in either a repository or explicit vault maintenance."""
    vault = get_active_vault()
    if project_path is not None and vault_context is None:
        project = Path(project_path)
        if not project.is_absolute():
            raise ValueError("project_path must be an absolute repository root path")
        status = inspect_project(project, vault)
        if not status.ready:
            raise ValueError(
                f"Project is not ready: {status.state}, vault_match={status.vault_match}, "
                f"metadata_valid={status.metadata_valid}, link={status.link_state}"
            )
        project_id = status.project_id
    else:
        project_id = _knowledge_project_id(
            vault, project_path, vault_context, require_project=True
        )
    assert project_id is not None
    return InstructionStore(vault, project_id)


@mcp.tool(annotations=_READ_ONLY)
def refinery_list_instruction_targets(
    project_path: str | None,
    target_id: str | None = None,
    skill_name: str | None = None,
    file_name: str | None = None,
    file_path: str | None = None,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """LLM向けファイルの現役・廃止対象をSkill名、ファイル名、相対パスで検索します。"""
    store = _instruction_store(project_path, vault_context)
    return instruction_ops.list_targets(
        store,
        instruction_ops.Selection(
            target_id=target_id, skill_name=skill_name, file_name=file_name, file_path=file_path
        ),
    )


@mcp.tool(annotations=_READ_ONLY)
def refinery_get_instruction_policy(
    project_path: str | None,
    target_id: str,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """対象固有のPolicyと親から引き継ぐ共通方針を出典別に返します。"""
    return instruction_ops.get_policy(_instruction_store(project_path, vault_context), target_id)


@mcp.tool(annotations=_READ_ONLY)
def refinery_search_instruction_history(
    project_path: str | None,
    target_id: str | None = None,
    skill_name: str | None = None,
    file_name: str | None = None,
    file_path: str | None = None,
    terms: list[str] | None = None,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """LLM向けファイルの変更理由を対象、名前、相対パス、検索語のAND条件で検索します。"""
    store = _instruction_store(project_path, vault_context)
    selection = instruction_ops.Selection(
        target_id=target_id, skill_name=skill_name, file_name=file_name, file_path=file_path
    )
    return instruction_ops.search_history(store, selection, terms or [])


@mcp.tool(annotations=_READ_ONLY)
def refinery_get_instruction_change(
    project_path: str | None,
    change_id: str,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """変更IDから判断の根拠・検証結果・方針の差分または統合後の要約を取得します。"""
    return instruction_ops.get_change(_instruction_store(project_path, vault_context), change_id)


@mcp.tool()
def refinery_record_instruction_change(
    project_path: str | None,
    change_id: str,
    targets: list[TargetEdit],
    change: str,
    reason: str,
    expected_revision: Revision,
    policies: dict[str, str] | None = None,
    evidence: list[str] | None = None,
    expected_behavior: str | None = None,
    result: str | None = None,
    related_changes: list[str] | None = None,
    protected: bool = False,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """一つの判断に関わる対象、変更理由、確認済みの方針を指定版にまとめて保存します。"""
    store = _instruction_store(project_path, vault_context)
    decision = RecordRequest(
        targets=targets,
        change=change,
        reason=reason,
        policies=policies or {},
        evidence=evidence or [],
        expected_behavior=expected_behavior,
        result=result,
        related_changes=related_changes or [],
        protected=protected,
    )
    return instruction_ops.record_change(store, change_id, expected_revision, decision)


@mcp.tool(annotations=_READ_ONLY)
def refinery_review_instructions(
    project_path: str | None,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """保存済みの指示履歴だけを検査し、対象別の件数、文字数、統合候補を返します。"""
    return instruction_ops.review(_instruction_store(project_path, vault_context))


@mcp.tool()
def refinery_compact_instruction_history(
    project_path: str | None,
    target_id: str,
    change_ids: list[str],
    summary_id: str,
    summary: str,
    expected_revision: Revision,
    approval_token: str | None = None,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """選んだ履歴を要約に統合します。復元不能時のapproval_tokenは明示承認後に限ります。"""
    return instruction_ops.compact(
        _instruction_store(project_path, vault_context),
        target_id,
        change_ids,
        summary_id,
        summary,
        expected_revision,
        approval_token,
    )


@mcp.tool()
def refinery_retire_instruction_target(
    project_path: str | None,
    target_id: str,
    reason: str,
    operation_id: str,
    expected_revision: Revision,
    replaced_by: str | None = None,
    approval_token: str | None = None,
    vault_context: VaultContext | None = None,
) -> dict[str, object]:
    """廃止理由を残し専用履歴を整理します。復元不能時のapproval_tokenは明示承認後に限ります。"""
    return instruction_ops.retire(
        _instruction_store(project_path, vault_context),
        target_id,
        reason,
        operation_id,
        expected_revision,
        replaced_by,
        approval_token,
    )


@mcp.tool()
def refinery_validate(vault_context: VaultContext | None = None) -> dict[str, object]:
    """vaultのtaxonomy、project、experience、memory、handoff、指示履歴を検証します。"""
    vault = _administrative_vault(vault_context)
    errors: list[dict[str, str]] = []
    checked = 0
    seen_ids: dict[tuple[str, str | None, str], Path] = {}
    taxonomy = _validated_taxonomy(vault, errors)
    if taxonomy is not None and taxonomy.updated_at is not None:
        checked += 1
    for project_store in sorted((vault / "projects").iterdir()):
        if not project_store.is_dir():
            continue
        path = project_store / PROJECT_METADATA
        try:
            read_project_metadata(vault, project_store.name)
            checked += 1
            handoff_checked, handoff_errors = validate_handoffs_at(vault, project_store.name)
            checked += handoff_checked
            errors.extend(handoff_errors)
            count, issues = validate_instructions_at(vault, project_store.name)
            checked += count
            errors.extend(issues)
        except (OSError, ValueError, RefineryCliError) as error:
            errors.append({"path": str(path.relative_to(vault)), "error": str(error)})
    for kind, owner, path in iter_knowledge_paths(vault, project_ids=None):
        relative = path.relative_to(vault)
        try:
            header, _ = read_knowledge_document(path, kind=kind, project_id=owner)
            key = (kind, owner, path.stem)
            if previous := seen_ids.get(key):
                raise ValueError(
                    f"duplicate {kind} ID {path.stem}: "
                    f"{previous.relative_to(vault)} and {relative}"
                )
            seen_ids[key] = path
            if kind == "experiences":
                validate_experience_references(vault, header)
            else:
                validate_memory_source_references(vault, header)
                validate_memory_successor(vault, header)
            if taxonomy is not None:
                tags = header["tags"]
                assert isinstance(tags, list)
                taxonomy.validate_assignment(tags)
            checked += 1
        except (OSError, ValueError, RefineryCliError) as error:
            errors.append({"path": str(path.relative_to(vault)), "error": str(error)})
    return {"valid": not errors, "checked": checked, "errors": errors}


def serve() -> None:
    """Run the MCP server over stdio."""
    mcp.run(transport="stdio")

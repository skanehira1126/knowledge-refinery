"""Create, validate, retrieve, and search experience and memory documents."""

from __future__ import annotations

from collections.abc import Iterator
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC
from datetime import datetime
import hashlib
from pathlib import Path
from pathlib import PurePosixPath
from pathlib import PureWindowsPath
import re
import secrets

from knowledge_refinery.errors import RefineryCliError
from knowledge_refinery.front_matter import render_front_matter
from knowledge_refinery.front_matter import split_front_matter
from knowledge_refinery.storage_ops import atomic_write_text
from knowledge_refinery.storage_ops import interprocess_lock
from knowledge_refinery.tag_taxonomy import read_tag_taxonomy
from knowledge_refinery.tag_taxonomy import validate_tag_path
from knowledge_refinery.tag_transaction import knowledge_lock
from knowledge_refinery.vault_ops import context_from_vault
from knowledge_refinery.vault_ops import resolve_project_context
from knowledge_refinery.vault_ops import validate_vault_root


EXPERIENCE_STATUS_CHOICES = ("completed", "inconclusive", "abandoned", "superseded")
CONFIDENCE_CHOICES = ("low", "medium", "high")
MEMORY_SCOPE_CHOICES = ("project", "shared")
EVIDENCE_TYPE_CHOICES = ("file", "git", "mlflow", "url", "external")
EVIDENCE_RETENTION_CHOICES = ("reference", "external", "source")
EVIDENCE_GIT_STATE_CHOICES = ("tracked", "untracked", "modified", "staged", "ignored", "deleted")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


@dataclass(frozen=True)
class SearchEntry:
    """Represent normalized metadata for one knowledge-search result."""

    path: Path
    project_id: str
    document_id: str
    title: str
    kind: str
    summary: str | None
    status: str
    scope: str | None
    confidence: str | None
    tags: tuple[str, ...]
    address: str | None
    recorded_at: str | None
    updated_at: str


@dataclass(frozen=True)
class SearchFilters:
    """Collect optional typed filters applied during knowledge search."""

    document_ids: tuple[str, ...] = ()
    source_experiences: tuple[str, ...] = ()
    related_experiences: tuple[str, ...] = ()
    evidence_types: tuple[str, ...] = ()
    scopes: tuple[str, ...] = ()
    confidences: tuple[str, ...] = ()
    recorded_from: datetime | None = None
    recorded_to: datetime | None = None
    include_archived: bool = False


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _new_id(title: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dt%H%M%Sz")
    return f"{stamp}-{_slug(title)[:40]}-{secrets.token_hex(8)}"


def _render(header: dict[str, object], body: str) -> str:
    return f"{render_front_matter(header)}\n{body.rstrip()}\n"


def _default_experience_body() -> str:
    return (
        "## 試したこと\n\n- \n\n"
        "## 分かったこと\n\n- \n\n"
        "## 微妙だった点・限界\n\n- \n\n"
        "## 次の可能性\n\n- \n"
    )


def _preserved_string_list(
    current: dict[str, object] | None, field: str, supplied: list[str] | None
) -> list[str]:
    if current is not None and supplied is None:
        value = current[field]
        assert isinstance(value, list)
        return [str(item) for item in value]
    return list(supplied or [])


def _effective_confidence(
    current: dict[str, object] | None,
    supplied: str | None,
    *,
    clear: bool,
) -> str | None:
    if clear:
        return None
    if current is not None and supplied is None:
        value = current.get("confidence")
        return str(value) if value is not None else None
    return supplied


def _preserved_evidence(
    current: dict[str, object] | None,
    supplied: Sequence[str | dict[str, str]] | None,
) -> list[dict[str, str]]:
    if current is not None and supplied is None:
        value = current["evidence"]
        assert isinstance(value, list)
        return [dict(item) for item in value if isinstance(item, dict)]
    return normalize_evidence(supplied or [])


def _validate_experience_options(
    *,
    status: str | None,
    document_id: str,
    filename: str | None,
    related_experiences: list[str] | None,
    supersedes: list[str] | None,
    confidence: str | None,
    clear_confidence: bool,
) -> None:
    if status is not None and status not in EXPERIENCE_STATUS_CHOICES:
        raise ValueError(f"Unsupported experience status: {status}")
    if not SLUG_RE.fullmatch(document_id):
        raise ValueError("experience_id must be a lowercase slug")
    if filename is not None and filename != f"{document_id}.md":
        raise ValueError("experience filename must match experience_id")
    if related_experiences is not None:
        _validate_slugs(related_experiences, field="related_experiences")
    if supersedes is not None:
        _validate_slugs(supersedes, field="supersedes")
    if clear_confidence and confidence is not None:
        raise ValueError("confidence and clear_confidence cannot be used together")
    _validate_confidence(confidence)


def parse_evidence_reference(reference: str) -> dict[str, str]:
    """Parse a compact evidence reference into its structured representation."""
    example = "Use --evidence file:reports/result.md or --evidence git:<commit>:reports/result.md"
    prefix, separator, value = reference.partition(":")
    if not separator or not value or reference.lstrip().startswith(("{", "[")):
        raise ValueError(f"Invalid evidence reference. {example}")
    if prefix == "untracked":
        return {
            "type": "file",
            "path": value,
            "git_state": "untracked",
            "retention": "reference",
        }
    if prefix == "file":
        return {"type": "file", "path": value, "retention": "reference"}
    if prefix == "git":
        commit, commit_separator, path = value.partition(":")
        if not commit_separator or not path:
            raise ValueError("git evidence must use git:<commit>:<path>")
        return {"type": "git", "commit": commit, "path": path, "retention": "source"}
    if prefix == "mlflow":
        return {"type": "mlflow", "uri": value, "retention": "external"}
    if prefix == "url":
        return {"type": "url", "uri": value, "retention": "external"}
    if prefix == "external":
        return {"type": "external", "uri": value, "retention": "external"}
    raise ValueError(f"Unsupported evidence type: {prefix}. {example}")


def upsert_experience(
    project: Path,
    *,
    title: str,
    purpose: str,
    status: str,
    experience_id: str | None,
    filename: str | None,
    tags: list[str] | None,
    evidence: list[str] | None,
    related_experiences: list[str] | None,
    supersedes: list[str] | None,
    confidence: str | None,
    body: str | None,
    expected_updated_at: str | None = None,
    clear_confidence: bool = False,
) -> Path:
    """Create or update an experience resolved from a repository project."""
    context = resolve_project_context(project)
    return upsert_experience_at(
        context.vault_root,
        context.project_id,
        title=title,
        purpose=purpose,
        status=status,
        experience_id=experience_id,
        filename=filename,
        tags=tags,
        evidence=evidence,
        related_experiences=related_experiences,
        supersedes=supersedes,
        confidence=confidence,
        body=body,
        expected_updated_at=expected_updated_at,
        clear_confidence=clear_confidence,
    )


def upsert_experience_at(
    vault: Path,
    project_id: str,
    *,
    title: str,
    purpose: str,
    status: str | None,
    experience_id: str | None,
    filename: str | None,
    tags: list[str] | None,
    evidence: Sequence[str | dict[str, str]] | None,
    related_experiences: list[str] | None,
    supersedes: list[str] | None,
    confidence: str | None,
    body: str | None,
    expected_updated_at: str | None = None,
    clear_confidence: bool = False,
) -> Path:
    """Create or update an experience at an explicit vault and project ID."""
    path, _ = record_experience_at(
        vault,
        project_id,
        title=title,
        purpose=purpose,
        status=status,
        experience_id=experience_id,
        filename=filename,
        tags=tags,
        evidence=evidence,
        related_experiences=related_experiences,
        supersedes=supersedes,
        confidence=confidence,
        body=body,
        expected_updated_at=expected_updated_at,
        clear_confidence=clear_confidence,
    )
    return path


def _read_for_upsert(
    path: Path, *, kind: str, project_id: str | None, expected_updated_at: str | None
) -> tuple[dict[str, object] | None, str | None]:
    """Check the revision and load values to preserve under the caller's write lock."""
    label = "experience" if kind == "experiences" else "memory"
    if not path.exists():
        if expected_updated_at is not None:
            raise ValueError(f"{label} does not exist; omit expected_updated_at to create it")
        return None, None
    header, body = read_knowledge_document(path, kind=kind, project_id=project_id)
    if expected_updated_at is None:
        raise ValueError(f"{label} already exists; read it and pass expected_updated_at to update")
    if expected_updated_at != header["updated_at"]:
        raise ValueError(f"{label} update conflict: expected_updated_at is stale")
    return header, body


def record_experience_at(
    vault: Path,
    project_id: str,
    *,
    title: str,
    purpose: str,
    status: str | None,
    experience_id: str | None,
    filename: str | None,
    tags: list[str] | None,
    evidence: Sequence[str | dict[str, str]] | None,
    related_experiences: list[str] | None,
    supersedes: list[str] | None,
    confidence: str | None,
    body: str | None,
    expected_updated_at: str | None,
    clear_confidence: bool,
) -> tuple[Path, dict[str, object]]:
    """Return the path and committed header together, even if another writer follows."""
    context = context_from_vault(vault, project_id)
    document_id = experience_id or _new_id(title)
    _validate_experience_options(
        status=status,
        document_id=document_id,
        filename=filename,
        related_experiences=related_experiences,
        supersedes=supersedes,
        confidence=confidence,
        clear_confidence=clear_confidence,
    )
    path = _find_document_path(context.project_store / "experiences", document_id, allow_new=True)
    with interprocess_lock(path), knowledge_lock(vault):
        current, current_body = _read_for_upsert(
            path,
            kind="experiences",
            project_id=project_id,
            expected_updated_at=expected_updated_at,
        )
        now = datetime.now(UTC).isoformat()
        if status is None:
            status = str(current["status"]) if current else "completed"
        if body is None:
            body = current_body
        effective_tags = _preserved_string_list(current, "tags", tags)
        structured_evidence = _preserved_evidence(current, evidence)
        effective_related = _preserved_string_list(
            current, "related_experiences", related_experiences
        )
        effective_supersedes = _preserved_string_list(current, "supersedes", supersedes)
        effective_confidence = _effective_confidence(current, confidence, clear=clear_confidence)
        header: dict[str, object] = {
            "schema_version": 2,
            "experience_id": document_id,
            "project_id": context.project_id,
            "title": title,
            "purpose": purpose,
            "status": status,
            "recorded_at": current["recorded_at"] if current else now,
            "updated_at": now,
            "tags": effective_tags,
            "evidence": structured_evidence,
            "related_experiences": effective_related,
            "supersedes": effective_supersedes,
            "confidence": effective_confidence,
        }
        validate_experience_references(context.vault_root, header)
        read_tag_taxonomy(context.vault_root).validate_assignment(effective_tags)
        atomic_write_text(path, _render(header, body or _default_experience_body()))
    return path, header


def upsert_memory(
    project: Path,
    *,
    title: str,
    summary: str,
    memory_id: str | None,
    filename: str | None,
    tags: list[str] | None,
    source_experiences: list[str] | None,
    shared: bool,
    confidence: str | None,
    body: str | None,
    expected_updated_at: str | None = None,
    clear_confidence: bool = False,
) -> Path:
    """Create or update project or shared memory for a repository project."""
    context = resolve_project_context(project)
    return upsert_memory_at(
        context.vault_root,
        context.project_id,
        title=title,
        summary=summary,
        memory_id=memory_id,
        filename=filename,
        tags=tags,
        source_experiences=source_experiences,
        shared=shared,
        confidence=confidence,
        body=body,
        expected_updated_at=expected_updated_at,
        clear_confidence=clear_confidence,
    )


def upsert_memory_at(
    vault: Path,
    project_id: str | None,
    *,
    title: str,
    summary: str,
    memory_id: str | None,
    filename: str | None,
    tags: list[str] | None,
    source_experiences: list[str] | None,
    shared: bool,
    confidence: str | None,
    body: str | None,
    expected_updated_at: str | None = None,
    clear_confidence: bool = False,
) -> Path:
    """Create or update memory at an explicit vault and project ID."""
    path, _ = record_memory_at(
        vault,
        project_id,
        title=title,
        summary=summary,
        memory_id=memory_id,
        filename=filename,
        tags=tags,
        source_experiences=source_experiences,
        shared=shared,
        confidence=confidence,
        body=body,
        expected_updated_at=expected_updated_at,
        clear_confidence=clear_confidence,
    )
    return path


def _memory_root(vault: Path, project_id: str | None, *, shared: bool) -> Path:
    if shared:
        return vault / "shared" / "memory"
    if project_id is None:
        raise ValueError("project memory requires an explicit project_id")
    return context_from_vault(vault, project_id).project_store / "memory"


def record_memory_at(
    vault: Path,
    project_id: str | None,
    *,
    title: str,
    summary: str,
    memory_id: str | None,
    filename: str | None,
    tags: list[str] | None,
    source_experiences: list[str] | None,
    shared: bool,
    confidence: str | None,
    body: str | None,
    expected_updated_at: str | None,
    clear_confidence: bool,
) -> tuple[Path, dict[str, object]]:
    """Return the path and committed header of a project or shared memory."""
    vault = validate_vault_root(vault)
    if project_id is not None and shared:
        context_from_vault(vault, project_id)
    document_id = memory_id or _slug(title)
    _validate_slugs([document_id], field="memory_id")
    expected_filename = f"{document_id}.md"
    if filename is not None and filename != expected_filename:
        raise ValueError("memory filename must match memory_id")
    if clear_confidence and confidence is not None:
        raise ValueError("confidence and clear_confidence cannot be used together")
    _validate_confidence(confidence)
    root = _memory_root(vault, project_id, shared=shared)
    path = _find_document_path(root, document_id, allow_new=True)
    scope = "shared" if shared else "project"
    owner = None if shared else project_id
    with interprocess_lock(path), knowledge_lock(vault):
        current, current_body = _read_for_upsert(
            path, kind="memory", project_id=owner, expected_updated_at=expected_updated_at
        )
        if body is None:
            body = current_body
        effective_sources = _preserved_string_list(
            current, "source_experiences", source_experiences
        )
        if not effective_sources:
            raise ValueError("memory requires at least one --source-experience")
        effective_tags = _preserved_string_list(current, "tags", tags)
        effective_confidence = _effective_confidence(current, confidence, clear=clear_confidence)
        header: dict[str, object] = {
            "schema_version": 2,
            "memory_id": document_id,
            "scope": scope,
            "project_id": owner,
            "status": "active",
            "title": title,
            "summary": summary,
            "source_experiences": effective_sources,
            "updated_at": datetime.now(UTC).isoformat(),
            "tags": effective_tags,
            "confidence": effective_confidence,
        }
        if current and current["status"] == "archived":
            header.update(
                status="archived",
                archive_reason=current["archive_reason"],
                superseded_by=current.get("superseded_by"),
            )
        validate_memory_source_references(vault, header)
        read_tag_taxonomy(vault).validate_assignment(effective_tags)
        atomic_write_text(path, _render(header, body or summary))
    return path, header


def archive_memory_at(
    vault: Path,
    project_id: str | None,
    memory_id: str,
    *,
    shared: bool,
    reason: str,
    expected_updated_at: str,
    superseded_by: str | None = None,
) -> dict[str, object]:
    """Retire an existing revision, preserving its body and linking an optional successor."""
    vault = validate_vault_root(vault)
    _validate_slugs([memory_id], field="memory_id")
    root = _memory_root(vault, project_id, shared=shared)
    path = _find_document_path(root, memory_id)
    # Serialize successor checks across scopes so concurrent retirements cannot form a cycle.
    with (
        interprocess_lock(vault / "memory-archive"),
        interprocess_lock(path),
        knowledge_lock(vault),
    ):
        header, body = read_knowledge_document(
            path, kind="memory", project_id=None if shared else project_id
        )
        if header["updated_at"] != expected_updated_at:
            raise ValueError("memory archive conflict: expected_updated_at is stale")
        if header["status"] == "archived":
            raise ValueError("memory is already archived")
        header.update(
            status="archived",
            archive_reason=reason.strip(),
            superseded_by=superseded_by,
            updated_at=datetime.now(UTC).isoformat(),
        )
        validate_document_header(header, kind="memory")
        validate_memory_successor(vault, header, require_active=True)
        tags = header["tags"]
        assert isinstance(tags, list)
        read_tag_taxonomy(vault).validate_assignment(tags)
        atomic_write_text(path, f"{render_front_matter(header)}\n{body}\n")
    return header


def search_documents(
    project: Path,
    *,
    kind: str,
    terms: list[str],
    project_ids: list[str],
    tags: list[str],
    statuses: list[str],
    all_projects: bool,
    filters: SearchFilters | None = None,
) -> list[SearchEntry]:
    """Search knowledge documents using a repository to resolve vault context."""
    if kind not in {"experiences", "memory"}:
        raise ValueError(f"Unsupported document kind: {kind}")
    context = resolve_project_context(project)
    return _search_documents(
        context.vault_root,
        context.project_id,
        kind=kind,
        terms=terms,
        project_ids=project_ids,
        tags=tags,
        statuses=statuses,
        all_projects=all_projects,
        filters=filters,
    )


def search_documents_at(
    vault: Path,
    current_project_id: str | None,
    *,
    kind: str,
    terms: list[str],
    project_ids: list[str],
    tags: list[str],
    statuses: list[str],
    all_projects: bool,
    filters: SearchFilters | None = None,
) -> list[SearchEntry]:
    """Search knowledge documents at an explicit vault and current project."""
    vault = validate_vault_root(vault)
    if current_project_id is not None:
        context_from_vault(vault, current_project_id)
    elif not (project_ids or all_projects or (filters and filters.scopes == ("shared",))):
        raise ValueError("Vault search requires project_ids, all_projects, or shared-only scopes")
    return _search_documents(
        vault,
        current_project_id,
        kind=kind,
        terms=terms,
        project_ids=project_ids,
        tags=tags,
        statuses=statuses,
        all_projects=all_projects,
        filters=filters,
    )


def _search_documents(
    vault: Path,
    current_project_id: str | None,
    *,
    kind: str,
    terms: list[str],
    project_ids: list[str],
    tags: list[str],
    statuses: list[str],
    all_projects: bool,
    filters: SearchFilters | None,
) -> list[SearchEntry]:
    if kind not in {"experiences", "memory"}:
        raise ValueError(f"Unsupported document kind: {kind}")
    active_filters = filters or SearchFilters()
    _validate_search_inputs(
        kind=kind,
        project_ids=project_ids,
        tags=tags,
        statuses=statuses,
        all_projects=all_projects,
        filters=active_filters,
    )
    for selected_project_id in project_ids:
        context_from_vault(vault, selected_project_id)
    selected = project_ids or ([current_project_id] if current_project_id else [])
    paths = iter_knowledge_paths(
        vault, project_ids=None if all_projects else selected, kinds=(kind,)
    )
    # A broken master must not hide existing documents needed to diagnose or fix it.
    try:
        taxonomy = read_tag_taxonomy(vault)
    except (OSError, ValueError):
        taxonomy = None
    entries: list[SearchEntry] = []
    lowered_terms = [term.casefold() for term in terms]
    for _, project_id, path in paths:
        try:
            text = path.read_text(encoding="utf-8")
            header, _ = parse_knowledge_document(text, path, kind=kind, project_id=project_id)
        except (OSError, ValueError, RefineryCliError):
            # Keep healthy knowledge searchable. refinery_validate reports the
            # malformed document with its path and exact reason.
            continue
        haystack = text.casefold()
        if any(term not in haystack for term in lowered_terms):
            continue
        if not _matches_filters(
            header,
            tags=tags,
            statuses=statuses,
            filters=active_filters,
            kind=kind,
        ):
            continue
        id_key = "experience_id" if kind == "experiences" else "memory_id"
        header_tags = header["tags"]
        assert isinstance(header_tags, list)
        entries.append(
            SearchEntry(
                path=path,
                project_id=project_id or "shared",
                document_id=str(header.get(id_key, path.stem)),
                title=str(header.get("title", path.stem)),
                kind="experience" if kind == "experiences" else "memory",
                summary=(str(header["summary"]) if kind == "memory" else str(header["purpose"])),
                status=str(header.get("status", "active")),
                scope=(str(header["scope"]) if kind == "memory" else None),
                confidence=(
                    str(header["confidence"]) if header.get("confidence") is not None else None
                ),
                tags=tuple(str(tag) for tag in header_tags),
                address=taxonomy.address_for(header_tags) if taxonomy else None,
                recorded_at=(str(header["recorded_at"]) if kind == "experiences" else None),
                updated_at=str(header["updated_at"]),
            )
        )
    entries.sort(
        key=lambda entry: parse_datetime_filter(entry.updated_at, end_of_day=False),
        reverse=True,
    )
    return entries


def _validate_search_inputs(
    *,
    kind: str,
    project_ids: list[str],
    tags: list[str],
    statuses: list[str],
    all_projects: bool,
    filters: SearchFilters,
) -> None:
    if all_projects and project_ids:
        raise ValueError("project_ids and all_projects cannot be used together")
    _validate_slugs(project_ids, field="project_ids")
    _validate_knowledge_tags(tags)
    if kind == "memory" and statuses:
        raise ValueError("statuses can only filter experiences")
    if kind == "experiences" and filters.include_archived:
        raise ValueError("include_archived can only filter memory")
    invalid_statuses = sorted(set(statuses).difference(EXPERIENCE_STATUS_CHOICES))
    if invalid_statuses:
        raise ValueError(f"Unsupported experience statuses: {', '.join(invalid_statuses)}")
    _validate_slugs(list(filters.document_ids), field="document_ids")
    _validate_slugs(list(filters.related_experiences), field="related_experiences")
    invalid_evidence = sorted(set(filters.evidence_types).difference(EVIDENCE_TYPE_CHOICES))
    if invalid_evidence:
        raise ValueError(f"Unsupported evidence types: {', '.join(invalid_evidence)}")
    invalid_scopes = sorted(set(filters.scopes).difference(MEMORY_SCOPE_CHOICES))
    if invalid_scopes:
        raise ValueError(f"Unsupported memory scopes: {', '.join(invalid_scopes)}")
    invalid_confidences = sorted(set(filters.confidences).difference(CONFIDENCE_CHOICES))
    if invalid_confidences:
        raise ValueError(f"Unsupported confidences: {', '.join(invalid_confidences)}")


def read_experience_at(
    vault: Path, project_id: str, experience_id: str
) -> tuple[Path, dict[str, object], str]:
    """Read and validate one experience identified within a vault project."""
    context = context_from_vault(vault, project_id)
    _validate_slugs([experience_id], field="experience_id")
    path = _find_document_path(context.project_store / "experiences", experience_id)
    header, body = read_knowledge_document(path, kind="experiences", project_id=project_id)
    return path, header, body


def read_memory_at(
    vault: Path,
    current_project_id: str | None,
    memory_id: str,
    *,
    scope: str,
    project_id: str | None = None,
) -> tuple[Path, dict[str, object], str]:
    """Read and validate one project or shared memory document."""
    vault = validate_vault_root(vault)
    if current_project_id is not None:
        context_from_vault(vault, current_project_id)
    _validate_slugs([memory_id], field="memory_id")
    if scope == "shared":
        if project_id is not None:
            raise ValueError("project_id must be omitted for shared memory")
        expected_project_id: str | None = None
    elif scope == "project":
        expected_project_id = project_id or current_project_id
    else:
        raise ValueError("scope must be project or shared")
    root = _memory_root(vault, expected_project_id, shared=scope == "shared")
    path = _find_document_path(root, memory_id)
    header, body = read_knowledge_document(path, kind="memory", project_id=expected_project_id)
    return path, header, body


def read_knowledge_document(
    path: Path, *, kind: str, project_id: str | None
) -> tuple[dict[str, object], str]:
    """Read one document under its expected project or shared scope."""
    return parse_knowledge_document(
        path.read_text(encoding="utf-8"), path, kind=kind, project_id=project_id
    )


def parse_knowledge_document(
    text: str, path: Path, *, kind: str, project_id: str | None
) -> tuple[dict[str, object], str]:
    """Check schema and storage identity without traversing other documents."""
    header, body = split_front_matter(text, source_path=path)
    validate_document_header(header, kind=kind)
    if kind == "experiences":
        if header["project_id"] != project_id:
            raise ValueError(f"experience project_id must match path project: {project_id}")
        document_id = header["experience_id"]
    else:
        if project_id is None and header["scope"] != "shared":
            raise ValueError("memory under shared/memory must use scope: shared")
        if header.get("project_id") != project_id:
            raise ValueError("project memory scope and project_id must match its path")
        header.setdefault("status", "active")
        document_id = header["memory_id"]
    if path.name != f"{document_id}.md":
        raise ValueError(f"{kind} filename must match document ID: {document_id}.md")
    return header, body


def _find_document_path(root: Path, document_id: str, *, allow_new: bool = False) -> Path:
    direct = _safe_child(root, f"{document_id}.md")
    if direct.is_file() and not allow_new:
        return direct
    candidates = sorted(root.rglob(f"{document_id}.md")) if root.is_dir() else []
    if not candidates:
        if allow_new:
            return direct
        raise ValueError(f"Unknown refinery document: {document_id}")
    if len(candidates) != 1:
        raise ValueError(f"Ambiguous refinery document ID: {document_id}")
    return _safe_child(root, str(candidates[0].relative_to(root)))


def _strict_documents(root: Path) -> Iterator[Path]:
    """Yield all Markdown files, rejecting redirects and propagating traversal errors."""
    if root.is_symlink():
        raise ValueError("Tag merge cannot follow directory symlinks")
    try:
        children = sorted(root.iterdir())
    except FileNotFoundError:
        return
    for path in children:
        if path.is_symlink():
            raise ValueError("Tag merge cannot follow symlinks")
        if path.is_dir():
            yield from _strict_documents(path)
        elif path.suffix == ".md":
            yield path


def iter_knowledge_paths(
    vault: Path,
    *,
    project_ids: Sequence[str] | None,
    kinds: tuple[str, ...] = ("experiences", "memory"),
    strict: bool = False,
) -> Iterator[tuple[str, str | None, Path]]:
    """Yield kind, owner and path. None selects all projects or denotes shared ownership."""
    roots: list[tuple[str, str | None, Path]] = []
    if strict and any((vault / name).is_symlink() for name in ("projects", "shared")):
        raise ValueError("Tag merge cannot follow vault directory symlinks")
    for project in sorted((vault / "projects").iterdir()):
        if strict and project.is_symlink():
            raise ValueError("Tag merge cannot follow project symlinks")
        if not project.is_dir() or (project_ids is not None and project.name not in project_ids):
            continue
        roots.extend((kind, project.name, project / kind) for kind in kinds)
    if "memory" in kinds:
        roots.append(("memory", None, vault / "shared" / "memory"))
    for kind, owner, root in roots:
        paths = _strict_documents(root) if strict else iter(sorted(root.rglob("*.md")))
        for path in paths:
            if path.name != "AGENTS.md":
                yield kind, owner, path


def _matches_filters(
    header: dict[str, object],
    *,
    tags: list[str],
    statuses: list[str],
    filters: SearchFilters,
    kind: str,
) -> bool:
    if kind == "memory" and header.get("status") == "archived" and not filters.include_archived:
        return False
    current_tags = header.get("tags", [])
    if not isinstance(current_tags, list) or any(
        not any(_tag_matches(current, requested) for current in current_tags) for requested in tags
    ):
        return False
    if statuses and header.get("status") not in statuses:
        return False
    id_key = "experience_id" if kind == "experiences" else "memory_id"
    if filters.document_ids and header.get(id_key) not in filters.document_ids:
        return False
    if not _contains_all(header, "source_experiences", filters.source_experiences):
        return False
    if not _contains_all(header, "related_experiences", filters.related_experiences):
        return False
    if filters.scopes and header.get("scope") not in filters.scopes:
        return False
    if filters.confidences and header.get("confidence") not in filters.confidences:
        return False
    if filters.evidence_types and not _matches_evidence_types(header, filters.evidence_types):
        return False
    return _matches_recorded_range(header, filters)


def _tag_matches(current: object, requested: str) -> bool:
    return isinstance(current, str) and (
        current == requested or current.startswith(f"{requested}/")
    )


def _contains_all(header: dict[str, object], key: str, expected: tuple[str, ...]) -> bool:
    if not expected:
        return True
    current = header.get(key, [])
    return isinstance(current, list) and all(value in current for value in expected)


def _matches_evidence_types(header: dict[str, object], expected: tuple[str, ...]) -> bool:
    evidence = header.get("evidence", [])
    if not isinstance(evidence, list):
        return False
    current_types = {
        item.get("type")
        for item in evidence
        if isinstance(item, dict) and isinstance(item.get("type"), str)
    }
    return all(value in current_types for value in expected)


def _matches_recorded_range(header: dict[str, object], filters: SearchFilters) -> bool:
    if filters.recorded_from is None and filters.recorded_to is None:
        return True
    value = header.get("recorded_at", header.get("updated_at"))
    if not isinstance(value, str):
        return False
    recorded_at = parse_datetime_filter(value, end_of_day=False)
    if filters.recorded_from is not None and recorded_at < filters.recorded_from:
        return False
    return filters.recorded_to is None or recorded_at <= filters.recorded_to


def parse_datetime_filter(value: str, *, end_of_day: bool) -> datetime:
    """Normalize an ISO date or datetime filter to an aware UTC datetime."""
    normalized = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise ValueError(f"Invalid ISO date or datetime: {value}") from error
    if len(value) == 10:
        parsed = parsed.replace(
            hour=23 if end_of_day else 0,
            minute=59 if end_of_day else 0,
            second=59 if end_of_day else 0,
            microsecond=999999 if end_of_day else 0,
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def validate_document_header(header: dict[str, object], *, kind: str) -> None:
    """Validate the schema and cross-field constraints of a document header."""
    if header.get("schema_version") != 2:
        raise ValueError("refinery document requires schema_version: 2")
    required = (
        (
            "experience_id",
            "project_id",
            "title",
            "purpose",
            "status",
            "recorded_at",
            "updated_at",
        )
        if kind == "experiences"
        else ("memory_id", "scope", "title", "summary", "updated_at")
    )
    for field in required:
        if not isinstance(header.get(field), str) or not str(header[field]).strip():
            raise ValueError(f"{kind} header requires non-empty string field: {field}")
    _validate_string_list(header, "tags")
    _validate_knowledge_tags(header["tags"])
    if kind == "experiences":
        _validate_slugs(
            [str(header["experience_id"]), str(header["project_id"])],
            field="experience_id and project_id",
        )
        status = header["status"]
        if status not in EXPERIENCE_STATUS_CHOICES:
            raise ValueError(f"Unsupported experience status: {status}")
        _validate_string_list(header, "related_experiences")
        _validate_string_list(header, "supersedes")
        related = header["related_experiences"]
        supersedes = header["supersedes"]
        assert isinstance(related, list)
        assert isinstance(supersedes, list)
        _validate_slugs([str(value) for value in related], field="related_experiences")
        _validate_slugs([str(value) for value in supersedes], field="supersedes")
        _validate_evidence(header.get("evidence"))
        _validate_document_timestamp(header["recorded_at"], field="recorded_at")
    else:
        _validate_memory_header(header)
    _validate_document_timestamp(header["updated_at"], field="updated_at")
    confidence = header.get("confidence")
    if confidence is not None and confidence not in CONFIDENCE_CHOICES:
        raise ValueError(f"Unsupported confidence: {confidence}")


def _validate_string_list(
    header: dict[str, object], field: str, *, require_nonempty: bool = False
) -> None:
    value = header.get(field)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{field} must be a list of strings")
    if require_nonempty and not value:
        raise ValueError(f"{field} must not be empty")
    if len(value) != len(set(value)):
        raise ValueError(f"{field} must not contain duplicates")


def _validate_knowledge_tags(value: object) -> None:
    assert isinstance(value, list)
    tags = [str(tag) for tag in value]
    if len(tags) != len(set(tags)):
        raise ValueError("tags must not contain duplicates")
    for tag in tags:
        validate_tag_path(tag, field="tags")


def _validate_memory_header(header: dict[str, object]) -> None:
    _validate_slugs([str(header["memory_id"])], field="memory_id")
    scope = header["scope"]
    if scope not in MEMORY_SCOPE_CHOICES:
        raise ValueError(f"Unsupported memory scope: {scope}")
    _validate_string_list(header, "source_experiences", require_nonempty=True)
    source_experiences = header["source_experiences"]
    assert isinstance(source_experiences, list)
    if scope == "shared":
        _validate_shared_source_format(source_experiences)
        if header.get("project_id") is not None:
            raise ValueError("shared memory project_id must be null")
    else:
        project_id = header.get("project_id")
        if not isinstance(project_id, str) or not project_id:
            raise ValueError("project memory requires non-empty project_id")
        _validate_project_source_format(source_experiences, project_id)

    status = header.get("status", "active")
    reason = header.get("archive_reason")
    successor = header.get("superseded_by")
    if status == "active":
        if reason is not None or successor is not None:
            raise ValueError("active memory cannot have archive_reason or superseded_by")
    elif status == "archived":
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("archived memory requires a non-empty archive_reason")
        if successor is not None and _memory_successor_key(header) == (
            header.get("project_id"),
            header["memory_id"],
        ):
            raise ValueError("superseded_by must not reference the memory itself")
    else:
        raise ValueError(f"Unsupported memory status: {status}")


def _memory_successor_key(header: dict[str, object]) -> tuple[str | None, str]:
    reference = header["superseded_by"]
    if not isinstance(reference, str):
        raise ValueError("superseded_by must be a memory reference")
    owner: str | None
    match reference.split("/"):
        case [memory_id]:
            owner = str(header["project_id"]) if header["scope"] == "project" else None
        case ["shared", memory_id]:
            owner = None
        case ["project", owner, memory_id]:
            _validate_slugs([owner], field="superseded_by project ID")
        case _:
            raise ValueError("superseded_by must use ID, shared/ID, or project/PROJECT/ID")
    _validate_slugs([memory_id], field="superseded_by memory ID")
    return owner, memory_id


def validate_memory_successor(
    vault: Path, header: dict[str, object], *, require_active: bool = False
) -> None:
    """Follow scoped successors; a new link must point to a currently active memory."""
    seen: set[tuple[str | None, str]] = set()
    while header.get("superseded_by") is not None:
        key = _memory_successor_key(header)
        if key in seen:
            raise ValueError("superseded_by contains a cycle")
        seen.add(key)
        owner, memory_id = key
        _, header, _ = read_memory_at(
            vault, owner, memory_id, scope="shared" if owner is None else "project"
        )
        if require_active and header["status"] != "active":
            raise ValueError("superseded_by must reference an active memory when archiving")


def _validate_evidence(value: object) -> None:
    if not isinstance(value, list):
        raise ValueError("evidence must be a list")
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("each evidence item must be a mapping")
        _validate_evidence_item(item)


def _validate_evidence_item(item: dict[object, object]) -> None:
    evidence_type = item.get("type")
    retention = item.get("retention")
    if evidence_type not in EVIDENCE_TYPE_CHOICES:
        raise ValueError(f"Unsupported evidence type: {evidence_type}")
    if retention not in EVIDENCE_RETENTION_CHOICES:
        raise ValueError(f"Unsupported evidence retention: {retention}")

    allowed_retentions = {
        "file": {"reference"},
        "git": {"source"},
        "mlflow": {"external"},
        "url": {"external"},
        "external": {"external"},
    }
    if retention not in allowed_retentions[str(evidence_type)]:
        raise ValueError(f"evidence type {evidence_type} does not support retention: {retention}")

    location_key = "path" if evidence_type in {"file", "git"} else "uri"
    if not isinstance(item.get(location_key), str) or not item[location_key]:
        raise ValueError(f"evidence type {evidence_type} requires {location_key}")
    _validate_evidence_fields(item, str(evidence_type))
    if location_key == "path":
        _validate_evidence_path(str(item[location_key]))
    if evidence_type == "git" and (not isinstance(item.get("commit"), str) or not item["commit"]):
        raise ValueError("evidence type git requires commit")
    git_state = item.get("git_state")
    if (
        evidence_type == "file"
        and git_state is not None
        and (not isinstance(git_state, str) or git_state not in EVIDENCE_GIT_STATE_CHOICES)
    ):
        expected = ", ".join(EVIDENCE_GIT_STATE_CHOICES)
        raise ValueError(
            f"Unsupported file evidence git_state: {git_state!r}; expected one of: {expected}"
        )


def _validate_evidence_fields(item: dict[object, object], evidence_type: str) -> None:
    allowed_fields = {
        "file": {"type", "path", "retention", "git_state"},
        "git": {"type", "path", "commit", "retention"},
        "mlflow": {"type", "uri", "retention"},
        "url": {"type", "uri", "retention"},
        "external": {"type", "uri", "retention"},
    }
    unexpected = sorted(
        str(field) for field in set(item).difference(allowed_fields[evidence_type])
    )
    if unexpected:
        raise ValueError(
            f"evidence type {evidence_type} has unsupported fields: {', '.join(unexpected)}"
        )


def _validate_evidence_path(value: str) -> None:
    posix = PurePosixPath(value)
    windows = PureWindowsPath(value)
    if (
        posix.is_absolute()
        or windows.is_absolute()
        or ".." in posix.parts
        or ".." in windows.parts
    ):
        raise ValueError(
            "evidence path must be repository-relative and must not contain .. "
            '(e.g. {"type":"file","path":"reports/result.md","retention":"reference"}). '
            "For committed evidence use type=git, commit=<sha>, path=reports/result.md, "
            "retention=source. For an external artifact use type=external, uri, "
            "retention=external."
        )


def normalize_evidence(
    evidence: Sequence[str | dict[str, str]],
) -> list[dict[str, str]]:
    """Normalize compact and structured evidence values, then validate them."""
    normalized = [
        parse_evidence_reference(item) if isinstance(item, str) else dict(item)
        for item in evidence
    ]
    _validate_evidence(normalized)
    return normalized


def _validate_slugs(values: list[str], *, field: str) -> None:
    if any(not SLUG_RE.fullmatch(value) for value in values):
        raise ValueError(f"{field} values must be lowercase slugs")


def _validate_document_timestamp(value: object, *, field: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO 8601 timestamp with timezone")
    normalized = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise ValueError(f"{field} must be an ISO 8601 timestamp with timezone") from error
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must be an ISO 8601 timestamp with timezone")


def _split_source_reference(reference: str) -> tuple[str | None, str]:
    project_id, separator, experience_id = reference.partition("/")
    if not separator:
        _validate_slugs([reference], field="source_experiences")
        return None, reference
    if not project_id or not experience_id or "/" in experience_id:
        raise ValueError("qualified source_experiences must use project-id/experience-id")
    _validate_slugs([project_id, experience_id], field="source_experiences")
    return project_id, experience_id


def _validate_shared_source_format(source_experiences: list[object]) -> None:
    qualified: list[tuple[str, str]] = []
    for source in source_experiences:
        if not isinstance(source, str):
            raise ValueError("source_experiences must be a list of strings")
        project_id, experience_id = _split_source_reference(source)
        if project_id is None:
            raise ValueError("shared memory source_experiences must use project-id/experience-id")
        qualified.append((project_id, experience_id))
    if len(qualified) < 2 or len({project_id for project_id, _ in qualified}) < 2:
        raise ValueError("shared memory requires experiences from at least two projects")


def _validate_project_source_format(
    source_experiences: list[object], current_project_id: str
) -> None:
    for source in source_experiences:
        if not isinstance(source, str):
            raise ValueError("source_experiences must be a list of strings")
        project_id, _ = _split_source_reference(source)
        if project_id is not None and project_id != current_project_id:
            raise ValueError("project memory cannot reference another project's experience")


def _experience_exists(vault: Path, project_id: str, experience_id: str) -> bool:
    try:
        read_experience_at(vault, project_id, experience_id)
    except (FileNotFoundError, ValueError, RefineryCliError):
        return False
    return True


def validate_memory_source_references(vault: Path, header: dict[str, object]) -> None:
    """Validate that every syntactically valid memory source still exists."""
    validate_document_header(header, kind="memory")
    sources = header["source_experiences"]
    assert isinstance(sources, list)
    scope = header["scope"]
    current_project_id = header.get("project_id")
    for source in sources:
        assert isinstance(source, str)
        qualified_project, experience_id = _split_source_reference(source)
        if qualified_project is not None:
            project_id = qualified_project
        elif scope == "project" and isinstance(current_project_id, str):
            project_id = current_project_id
        else:
            raise ValueError(f"Ambiguous source experience: {source}")
        if not _experience_exists(vault, project_id, experience_id):
            raise ValueError(f"Unknown source experience: {project_id}/{experience_id}")


def validate_experience_references(vault: Path, header: dict[str, object]) -> None:
    """Validate related and superseded experience references in the same project."""
    validate_document_header(header, kind="experiences")
    project_id = str(header["project_id"])
    experience_id = str(header["experience_id"])
    related = header["related_experiences"]
    supersedes = header["supersedes"]
    assert isinstance(related, list)
    assert isinstance(supersedes, list)
    overlapping = sorted(set(related).intersection(supersedes))
    if overlapping:
        raise ValueError(
            "related_experiences and supersedes must not overlap: " + ", ".join(overlapping)
        )
    for field, references in (
        ("related_experiences", related),
        ("supersedes", supersedes),
    ):
        for reference in references:
            assert isinstance(reference, str)
            if reference == experience_id:
                raise ValueError(f"{field} must not reference the experience itself")
            if not _experience_exists(vault, project_id, reference):
                raise ValueError(f"Unknown {field} experience: {project_id}/{reference}")


def _validate_confidence(confidence: str | None) -> None:
    if confidence is not None and confidence not in CONFIDENCE_CHOICES:
        raise ValueError(f"Unsupported confidence: {confidence}")


def _safe_child(root: Path, filename: str) -> Path:
    path = (root / filename).resolve()
    if root.resolve() not in path.parents:
        raise ValueError("document path must remain inside the selected refinery directory")
    if path.name != Path(filename).name:
        raise ValueError("document path must preserve the requested filename")
    return path

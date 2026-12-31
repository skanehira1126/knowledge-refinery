"""Browse tag definitions and document usage across the central vault."""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from pathlib import Path

from typing_extensions import TypedDict

from knowledge_refinery.errors import RefineryCliError
from knowledge_refinery.experience_ops import iter_knowledge_paths
from knowledge_refinery.experience_ops import read_knowledge_document
from knowledge_refinery.tag_taxonomy import TAG_TAXONOMY
from knowledge_refinery.tag_taxonomy import TAG_TAXONOMY_SCHEMA_VERSION
from knowledge_refinery.tag_taxonomy import TagTaxonomy
from knowledge_refinery.tag_taxonomy import parent_tag_of
from knowledge_refinery.tag_taxonomy import read_tag_taxonomy
from knowledge_refinery.tag_taxonomy import update_tag_description
from knowledge_refinery.tag_taxonomy import validate_tag_path
from knowledge_refinery.tag_taxonomy import validate_tag_taxonomy
from knowledge_refinery.vault_ops import context_from_vault
from knowledge_refinery.vault_ops import validate_vault_root


__all__ = [
    "TAG_TAXONOMY",
    "TAG_TAXONOMY_SCHEMA_VERSION",
    "TagBrowseResult",
    "TagSearchResult",
    "TagResult",
    "TagTaxonomy",
    "browse_knowledge_tags",
    "inventory_knowledge_tags",
    "search_knowledge_tags",
    "read_tag_taxonomy",
    "update_tag_description",
    "validate_tag_path",
    "validate_tag_taxonomy",
]


class TagResult(TypedDict):
    """Describe one tag and its aggregate document usage."""

    tag: str
    segment: str
    description: str | None
    defined: bool
    direct_count: int
    document_count: int
    experience_count: int
    project_memory_count: int
    shared_memory_count: int
    has_children: bool


class _TagListing(TypedDict):
    all_projects: bool
    includes_shared_memory: bool
    taxonomy_updated_at: str | None
    taxonomy_schema_version: int
    unaddressed_count: int
    skipped_count: int
    tags: list[TagResult]


class TagBrowseResult(_TagListing):
    """Describe the immediate children returned by tag browsing."""

    parent_tag: str | None
    parent: TagResult | None


class TagSearchResult(_TagListing):
    """Describe tags whose path or description matches all search terms."""

    terms: list[str]


@dataclass
class _TagUsage:
    documents: dict[str, dict[str, set[str]]] = field(default_factory=dict)
    unaddressed_count: int = 0
    skipped_count: int = 0


def browse_knowledge_tags(
    vault: Path,
    project_id: str | None,
    *,
    parent_tag: str | None = None,
    all_projects: bool = False,
) -> TagBrowseResult:
    """List immediate tag children and their usage for the requested scope."""
    if parent_tag is not None:
        validate_tag_path(parent_tag, field="parent_tag")
    listing, parent = _list_tags(vault, project_id, all_projects, parent_tag=parent_tag)
    return {"parent_tag": parent_tag, "parent": parent, **listing}


def search_knowledge_tags(
    vault: Path,
    project_id: str | None,
    *,
    terms: list[str],
    all_projects: bool = False,
) -> TagSearchResult:
    """Search tag paths and descriptions using AND-matched terms."""
    if not terms or any(not term.strip() for term in terms):
        raise ValueError("tag search requires one or more non-empty terms")
    listing, _ = _list_tags(vault, project_id, all_projects, terms=terms)
    return {"terms": terms, **listing}


def inventory_knowledge_tags(
    vault: Path, project_id: str | None, *, all_projects: bool
) -> TagSearchResult:
    """Return every known path and its counts from one scan of the selected scope.

    Args:
        vault: Active vault root.
        project_id: Registered project, or None for explicit vault maintenance.
        all_projects: Include all projects in addition to shared memory.
    """
    listing, _ = _list_tags(vault, project_id, all_projects, terms=[])
    return {"terms": [], **listing}


def _list_tags(
    vault: Path,
    project_id: str | None,
    all_projects: bool,
    *,
    parent_tag: str | None = None,
    terms: list[str] | None = None,
) -> tuple[_TagListing, TagResult | None]:
    validate_vault_root(vault)
    if project_id is not None:
        context_from_vault(vault, project_id)
    elif not all_projects:
        raise ValueError("Vault tag usage requires project_id or all_projects")
    taxonomy = read_tag_taxonomy(vault)
    usage = _collect_tag_usage(vault, project_id, taxonomy, all_projects=all_projects)
    known_tags = _known_tags(taxonomy.descriptions, usage.documents)
    lowered_terms = [term.casefold() for term in terms or []]
    matches = []
    for tag in sorted(known_tags):
        if terms is None and parent_tag_of(tag) != parent_tag:
            continue
        description = taxonomy.descriptions.get(tag, "")
        haystack = f"{tag}\n{description}".casefold()
        if all(term in haystack for term in lowered_terms):
            matches.append(_tag_result(tag, known_tags, taxonomy.descriptions, usage.documents))
    parent = (
        _tag_result(parent_tag, known_tags, taxonomy.descriptions, usage.documents)
        if parent_tag is not None and parent_tag in known_tags
        else None
    )
    return {
        "all_projects": all_projects,
        "includes_shared_memory": True,
        "taxonomy_updated_at": taxonomy.updated_at,
        "taxonomy_schema_version": taxonomy.schema_version,
        "unaddressed_count": usage.unaddressed_count,
        "skipped_count": usage.skipped_count,
        "tags": matches,
    }, parent


def _collect_tag_usage(
    vault: Path, project_id: str | None, taxonomy: TagTaxonomy, *, all_projects: bool
) -> _TagUsage:
    usage = _TagUsage()
    selected = [project_id] if project_id is not None else []
    for kind, owner, path in iter_knowledge_paths(
        vault, project_ids=None if all_projects else selected
    ):
        category = "experiences"
        if kind == "memory":
            category = "shared_memory" if owner is None else "project_memory"
        try:
            header, _ = read_knowledge_document(path, kind=kind, project_id=owner)
        except (OSError, ValueError, RefineryCliError):
            usage.skipped_count += 1
            continue
        if kind == "memory" and header.get("status") == "archived":
            continue
        document_key = str(path.relative_to(vault))
        tags = header.get("tags", [])
        assert isinstance(tags, list)
        if taxonomy.address_for(tags) is None:
            usage.unaddressed_count += 1
        for tag in tags:
            assert isinstance(tag, str)
            usage.documents.setdefault(tag, {}).setdefault(category, set()).add(document_key)
    return usage


def _known_tags(descriptions: dict[str, str], usage: dict[str, dict[str, set[str]]]) -> set[str]:
    known: set[str] = set()
    for tag in descriptions.keys() | usage.keys():
        segments = tag.split("/")
        known.update("/".join(segments[:index]) for index in range(1, len(segments) + 1))
    return known


def _tag_result(
    tag: str,
    known_tags: set[str],
    descriptions: dict[str, str],
    usage: dict[str, dict[str, set[str]]],
) -> TagResult:
    direct = _documents_for_tag(tag, usage, include_descendants=False)
    total = _documents_for_tag(tag, usage, include_descendants=True)
    return {
        "tag": tag,
        "segment": tag.rsplit("/", 1)[-1],
        "description": descriptions.get(tag),
        "defined": tag in descriptions,
        "direct_count": len(set().union(*direct.values())) if direct else 0,
        "document_count": len(set().union(*total.values())) if total else 0,
        "experience_count": len(total.get("experiences", set())),
        "project_memory_count": len(total.get("project_memory", set())),
        "shared_memory_count": len(total.get("shared_memory", set())),
        "has_children": any(parent_tag_of(candidate) == tag for candidate in known_tags),
    }


def _documents_for_tag(
    requested: str,
    usage: dict[str, dict[str, set[str]]],
    *,
    include_descendants: bool,
) -> dict[str, set[str]]:
    documents: dict[str, set[str]] = {}
    for current, categories in usage.items():
        if current != requested and not (
            include_descendants and current.startswith(f"{requested}/")
        ):
            continue
        for category, paths in categories.items():
            documents.setdefault(category, set()).update(paths)
    return documents

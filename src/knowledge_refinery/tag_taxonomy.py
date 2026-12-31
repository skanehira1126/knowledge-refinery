"""Define the vault-wide tag trees and the address contract for knowledge documents."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC
from datetime import datetime
from pathlib import Path
import re

import yaml

from knowledge_refinery.storage_ops import atomic_write_text
from knowledge_refinery.storage_ops import interprocess_lock
from knowledge_refinery.tag_transaction import TAG_TAXONOMY as TAG_TAXONOMY
from knowledge_refinery.tag_transaction import knowledge_lock


TAG_TAXONOMY_SCHEMA_VERSION = 2
DEFAULT_TAG_DESCRIPTIONS = {
    "domain": "対象となる業務・知識領域",
    "artifact": "作成・変更した成果物の種類",
    "task": "実施した作業の種類",
    "tech": "ナレッジ内で扱う技術",
    "issue": "発生した問題や障害の分類",
}


def validate_tag_path(tag: str, *, field: str = "tag") -> None:
    """Check the syntax shared by paths in the master, documents and search filters."""
    segments = tag.split("/")
    if len(segments) > 3 or any(
        not re.fullmatch(r"[a-z0-9][a-z0-9-]*", segment) for segment in segments
    ):
        raise ValueError(f"{field} must use one to three lowercase slug segments separated by /")


def parent_tag_of(tag: str) -> str | None:
    """Return the parent path, or None for a root."""
    return tag.rpartition("/")[0] or None


@dataclass(frozen=True)
class TagTaxonomy:
    """Hold a single revision of the shared tag master."""

    updated_at: str | None
    descriptions: dict[str, str]
    schema_version: int = TAG_TAXONOMY_SCHEMA_VERSION

    def as_dict(self) -> dict[str, object]:
        """Serialize the taxonomy in its persisted schema."""
        return {
            "schema_version": self.schema_version,
            "updated_at": self.updated_at,
            "tags": {
                tag: {"description": description}
                for tag, description in sorted(self.descriptions.items())
            },
        }

    def address_for(self, tags: Sequence[str]) -> str | None:
        """Resolve only an unambiguous, registered address under domain."""
        domains = [tag for tag in tags if tag == "domain" or tag.startswith("domain/")]
        if len(domains) != 1 or domains[0] == "domain":
            return None
        address = domains[0]
        if self.schema_version != TAG_TAXONOMY_SCHEMA_VERSION or address not in self.descriptions:
            return None
        return address

    def validate_assignment(self, tags: Sequence[str]) -> None:
        """Require one address and check every auxiliary tag against this revision."""
        self.require_current()
        unknown = sorted(set(tags).difference(self.descriptions))
        if unknown:
            raise ValueError(
                "Unregistered knowledge tags: "
                + ", ".join(unknown)
                + ". Check the tag tree and register missing paths before saving."
            )
        if self.address_for(tags) is None:
            raise ValueError("Knowledge requires exactly one domain/<topic>[/<detail>] address")

    def require_current(self) -> None:
        """Block writes until the master has been upgraded."""
        if self.schema_version != TAG_TAXONOMY_SCHEMA_VERSION:
            missing = _missing_parents(self.descriptions)
            detail = " Missing parents: " + ", ".join(missing) if missing else ""
            raise ValueError(
                "Upgrade knowledge-tags.yaml from v1 to v2 via tag describe." + detail
            )


def _missing_parents(descriptions: dict[str, str]) -> list[str]:
    """Identify gaps in older dictionaries without inventing definitions."""
    return sorted(
        {
            parent
            for tag in descriptions
            if (parent := parent_tag_of(tag)) and parent not in descriptions
        }
    )


def _write_taxonomy(path: Path, descriptions: dict[str, str], version: int) -> TagTaxonomy:
    """Commit a new revision while the caller holds the taxonomy lock."""
    result = TagTaxonomy(datetime.now(UTC).isoformat(), descriptions, version)
    atomic_write_text(path, yaml.safe_dump(result.as_dict(), sort_keys=False, allow_unicode=True))
    return result


def initialize_taxonomy(vault: Path) -> bool:
    """Seed the five trees once. Even forced vault setup preserves existing definitions."""
    path = vault / TAG_TAXONOMY
    with interprocess_lock(path), knowledge_lock(vault):
        if path.exists():
            return False
        _write_taxonomy(path, dict(DEFAULT_TAG_DESCRIPTIONS), TAG_TAXONOMY_SCHEMA_VERSION)
        return True


def _validate_updated_at(value: object) -> None:
    if not isinstance(value, str):
        raise ValueError("tag taxonomy updated_at must be an ISO 8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError("tag taxonomy updated_at must be an ISO 8601 timestamp") from error
    if parsed.tzinfo is None:
        raise ValueError("tag taxonomy updated_at must include a timezone")


def _read_definitions(tags: object) -> dict[str, str]:
    if not isinstance(tags, dict):
        raise ValueError("tag taxonomy tags must be a mapping")
    descriptions: dict[str, str] = {}
    for tag, definition in tags.items():
        if not isinstance(tag, str):
            raise ValueError("tag taxonomy keys must be strings")
        validate_tag_path(tag, field="tag taxonomy key")
        if not isinstance(definition, dict):
            raise ValueError(f"tag taxonomy definition must be a mapping: {tag}")
        description = definition.get("description")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"tag taxonomy description must not be empty: {tag}")
        descriptions[tag] = description
    return descriptions


def validate_tag_taxonomy(raw: object) -> TagTaxonomy:
    """Parse a persisted master, accepting v1 for inspection and explicit upgrades."""
    if not isinstance(raw, dict):
        raise ValueError("tag taxonomy must be a mapping")
    version = raw.get("schema_version")
    if type(version) is not int or version not in (1, TAG_TAXONOMY_SCHEMA_VERSION):
        raise ValueError(f"Unsupported tag taxonomy schema: {version}")
    _validate_updated_at(raw.get("updated_at"))
    descriptions = _read_definitions(raw.get("tags"))
    if version == 1:
        descriptions = DEFAULT_TAG_DESCRIPTIONS | descriptions
    else:
        missing = sorted(DEFAULT_TAG_DESCRIPTIONS.keys() - descriptions.keys())
        if missing:
            raise ValueError("Missing initial tag roots: " + ", ".join(missing))
        missing = _missing_parents(descriptions)
        if missing:
            raise ValueError("Missing parent tags: " + ", ".join(missing))
    return TagTaxonomy(str(raw["updated_at"]), descriptions, version)


def read_tag_taxonomy(vault: Path) -> TagTaxonomy:
    """Expose the initial trees without writing when inspecting a pre-master vault."""
    path = vault / TAG_TAXONOMY
    if not path.exists():
        return TagTaxonomy(None, dict(DEFAULT_TAG_DESCRIPTIONS))
    try:
        return validate_tag_taxonomy(yaml.safe_load(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as error:
        raise ValueError(f"Invalid {TAG_TAXONOMY}: {error}") from error


def _check_revision(current: TagTaxonomy, expected: str | None) -> None:
    if current.updated_at == expected:
        return
    if current.updated_at is None:
        raise ValueError("tag taxonomy does not exist; omit expected_updated_at to create it")
    if expected is None:
        raise ValueError("tag taxonomy already exists; browse and pass expected_updated_at")
    raise ValueError("tag taxonomy update conflict: expected_updated_at is stale")


def update_tag_description(
    vault: Path,
    *,
    tag: str,
    description: str,
    expected_updated_at: str | None,
    approve_new_root: bool = False,
) -> TagTaxonomy:
    """Register one path or edit its description with revision and root approval checks."""
    validate_tag_path(tag)
    if not description.strip():
        raise ValueError("tag description must not be empty")
    path = vault / TAG_TAXONOMY
    with interprocess_lock(path), knowledge_lock(vault):
        current = read_tag_taxonomy(vault)
        _check_revision(current, expected_updated_at)
        parent = parent_tag_of(tag)
        if parent is not None and parent not in current.descriptions:
            raise ValueError(f"Register parent tag first: {parent}")
        if parent is None and tag not in current.descriptions and approve_new_root is not True:
            raise ValueError(
                f"New root tag {tag} requires explicit user approval (approve_new_root)"
            )
        descriptions = {**current.descriptions, tag: description.strip()}
        # A v1 dictionary may have several disconnected leaves. Preserve every definition
        # and accept parent repairs one at a time until a complete v2 tree can be written.
        version = 1 if _missing_parents(descriptions) else TAG_TAXONOMY_SCHEMA_VERSION
        return _write_taxonomy(path, descriptions, version)

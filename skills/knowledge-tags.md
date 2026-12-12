# Knowledge tags

Use the vault's `knowledge-tags.yaml` v2 master for experiences and project/shared memories.
Project discovery tags and issue labels have separate rules.

## Find a path

Use `refinery_search_knowledge_tags` for a concept or `refinery_browse_knowledge_tags` for
the immediate children of `parent_tag` (omit it for roots). For an exact path, inspect
`parent` even if `tags` is empty. A null parent for a supplied path means it is unknown.
Reuse a verified path while the
taxonomy revision is unchanged. A parent filter includes descendants.

For a coverage check, inspect the relevant branch and list documents using `tags` without
`terms` in the same scope. Report scope and counts. A defined path with zero uses differs
from an undefined path. Check `unaddressed_count` and `skipped_count` across the selected
scope before claiming coverage. Auxiliary tags are optional. Counts omit archived memories.

## Assign or register

1. Choose exactly one registered subject under `domain/`, such as `domain/ml/feature-selection`.
   Use the narrowest fitting definition. Add relevant auxiliary tags for artifacts (`artifact`),
   work (`task`), technology (`tech`), problems (`issue`) or another registered tree.
2. When a write is authorized, check for equivalent tags before adding a missing path. Use
   one to three lowercase slug segments separated by `/`. Register each missing level from
   the parent down with `refinery_update_tag_description`, a stable nonempty `description`
   and the latest `taxonomy_updated_at` as `expected_updated_at` (omit only when null).
   Use each returned revision for the next write. On a conflict, recheck the branch.
3. A new top-level tree requires the user's explicit approval of its name, meaning and vault-wide
   effect. Only then pass `approve_new_root: true`. Children of an existing tree need no separate
   approval. If an optional tree is pending, continue with the registered address.
4. Send the complete `tags` array to the record tool. On update, omission preserves valid tags.
   Verify the saved tags on readback. Never invent a catch-all address to make a write pass.

## Repair

Only paths with `defined: true` in v2 are assignable. During authorized migration of a v1
dictionary, register missing parents first. If none are missing, resave one existing description
unchanged. Check the returned `taxonomy_schema_version` reaches 2. Review `refinery_validate`
for records needing individual repair. Preserve existing meanings, avoid parallel spellings,
and do not implicitly rename or delete tags. Search, audit and proposal alone never register tags.

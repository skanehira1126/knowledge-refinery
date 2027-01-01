---
name: refinery-maintenance
description: Knowledge Refinery vaultや利用repoで行うLLM向けファイルの棚卸し、vault保守、定期棚卸し、品質監査、指定したナレッジ・metadata・taxonomyの修復に使う。通常の開発レビューや単発の保存確認、repo設定診断は対象外。
---

# Refinery maintenance

Read the [shared operating rules](../operating-rules.md) for authorization,
blocked operations, and completion. Input is the requested vault, project set, or records and
any reported defects. An audit-only or proposal-only request returns findings and repair candidates;
a repair request authorizes evidence-based fixes, including memory revisions and archival
within the requested scope.

## Choose the review scope

- **Vault audit or periodic reconciliation:** start with `refinery_validate` and review project
  metadata, evidence, knowledge quality, and taxonomy across the requested scope.
- **Targeted review or repair:** inspect the specified records and the sources needed to assess
  them. Choose only the relevant checks below. A factual metadata or tag-description correction
  does not require a survey of unrelated projects, memories, or tags.
- **Schema or provenance defects:** use `refinery_validate` to establish the errors. This tool always
  scans the active vault; it has no project or record filter. Report unrelated errors separately
  without treating them as permission for additional repairs.

For an opened central vault, establish the context in
[direct vault maintenance](../vault-maintenance.md) before choosing tools. From a product repo,
use the shared repo access check. Vault-wide validation and project listing remain available
independently; never switch access routes to bypass a repo opt-out.

The desktop app uses `refinery_open_sidebar` and `refinery_sidebar_project_status`
for UI launch and repo checks, and `refinery_sidebar_tag_inventory` to list all tag paths
in the selected scope. Zero counts exclude archived memories. These app-only tools do not grant access or replace the
shared repo access check.

## Check the affected knowledge

- For periodic inventories, vault audits and targeted instruction reviews, follow
  [refinery-instructions](../refinery-instructions/SKILL.md) and its
  [maintenance workflow](../refinery-instructions/references/maintenance.md).
  Check only saved records from the central vault. Compare live files only in the verified
  product repo. Report candidates without writes for audit-only requests. During authorized
  upkeep assess compaction candidates and confirmed retirements under the shared recovery rule.
- For project metadata, inspect current values and propose partial factual updates. Keep
  purpose/domain tags lowercase kebab-case, technology names in `technologies`, and local paths
  or unsupported guesses out of metadata. Preserve the project ID.
- For knowledge quality in a product repo, search current project memory together with shared
  memory, then current project experiences. In direct vault maintenance, start with the requested
  project set or shared scope. Choose cross-project IDs with `refinery_list_projects` and pass `project_ids`;
  use `all_projects: true` only for a necessary vault-wide review, never together with `project_ids`.
  Inspect relevant low-confidence records, duplicates, conflicts, stale principles, and source
  experiences. For a retirement candidate, identify which conditions still apply and the successor
  if one covers them all. Use `include_archived: true` when tracing prior decisions or successor
  links. A moved or missing evidence reference is a limitation, not grounds to delete a conclusion.
- For taxonomy, read [knowledge-tags.md](../knowledge-tags.md) and inspect the affected branches,
  missing parents, unregistered paths and records without a unique domain address. Upgrade a
  v1 dictionary only within an authorized repair. Keep document repairs within the requested scope.

For a vault-wide leaf-tag merge, direct the user to the sidebar's tag management view.
The app obtains `refinery_preview_tag_merge` and uses `refinery_apply_tag_merge` only after
the user confirms the displayed changes. It pairs `refinery_tag_merge_status` with
`refinery_undo_tag_merge` for an explicit undo or recovery. These tools are app-only.
Never infer consent to merge from a spelling similarity or reproduce a merge with individual
document updates. Report blocked or stale proposals for review.

## Repair and finish

Apply authorized factual metadata or taxonomy fixes with the current revision and read them back.
Use `refinery-experience` for experience content updates and `refinery-memory` for memory creation,
revision, or archival; those skills own evidence, conflict handling, and readback.

After schema or provenance repair, or writes made during a vault audit, run `refinery_validate`
once for the batch. A targeted factual update normally finishes after readback; validate more broadly
only if a concrete integrity concern remains. For a read-only audit, the initial validation is
sufficient unless the state changed or an unresolved concern requires another check.

Review the affected central-vault Git diff, including new files, after writes. Without vault Git,
review the changed files and report that limitation. Report unresolved paths and reasons; unrelated
pre-existing errors do not block completion of an otherwise verified targeted repair. Make no
product-repository changes as part of vault maintenance.

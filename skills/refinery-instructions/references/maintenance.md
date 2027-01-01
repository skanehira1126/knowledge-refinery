# Instruction maintenance

Use the same scope and access check as [the main workflow](../SKILL.md).
Audit-only and proposal-only requests stop after reporting findings. Neither retirement nor
compaction is a preview call. Both can delete originals immediately.

## Reconcile during refinery-maintenance

1. For each in-scope project call `refinery_review_instructions`. Check errors before any write.
   On a pending retirement inspect `refinery_list_instruction_targets` for its operation ID,
   original revision, reason and successor. Resume only the matching authorized operation.
   Report conflicting records without changing them.
2. **Opened central vault** — inspect only saved records. Use `project_path: null` and the
   verified `vault_context` with one `project_id` per call. Report that live-file checks
   were out of scope. Never infer a checkout path, explore worktrees, open product evidence
   or run the scanner here.
3. **Verified product repo** — pipe the unfiltered `refinery_list_instruction_targets` JSON
   object into `python3 /absolute/path/to/this/skill/scripts/scan.py "$PROJECT_ROOT"`
   (Python 3.11+). Use the script next to this reference's parent directory. It checks registered
   paths and discovers AGENTS.md, CLAUDE.md and SKILL.md outside nested repositories,
   maintenance, links and common dependency directories. Report skipped or unreadable paths,
   baseline missing (`initial`), new, changed, missing and possible moves separately.
   Compare with a known earlier product commit when available. Inspect current files and
   the diff to establish identity and intent. A different hash, matching bytes or absence
   in one worktree is insufficient evidence of intent, identity or retirement.
4. In write-enabled maintenance, record verified changes via the main workflow. For a new
   discovery with confirmed purpose but unknown origin, describe the current registration
   and evidence only. Leave unresolved differences as findings. Never modify the product
   files as a side effect of an inventory.

## Select and apply

- Only after confirming retirement and its reason, call `refinery_retire_instruction_target`
  with `target_id`, `reason`, unique `operation_id`, `expected_revision` and optional active
  `replaced_by`. Resolve dependent child policy links first. Verify the retired entry and
  remaining shared or referenced history. A same-name replacement needs a fresh identity.
- During authorized maintenance, inspect `candidate_ids` for each target at 20 unsummarized
  changes or 20,000 body characters. Read the details. Keep the latest five, policy sources,
  protected, referenced and shared decisions intact. Also exclude important constraints,
  distinct failures, unresolved exceptions or any changes whose rationale would be lost.
  If at least two eligible entries have a coherent explanation, write a concise `summary`
  preserving what changed, why, applicable conditions, evidence, exceptions and outcomes.
  Call `refinery_compact_instruction_history` with `target_id`, `change_ids`, new `summary_id`,
  `summary` and `expected_revision`. Check an original ID resolves to the summary with the
  correct period, aliases and sources. Otherwise leave originals intact.
- Both tools check each removed record against the vault Git HEAD. A result of
  `approval_required` means no deletion. Present the affected IDs, unrecoverable originals,
  retained references and impact. Only after explicit approval of this exact scope repeat
  the identical request with its `approval_token`. Never simulate approval or auto-commit.
  If contents, targets or revision changed, reassess before proceeding. Reread the revision
  after every operation. No exception applies to deleting ordinary knowledge.

## Manual migration only

On explicit request, review the selected existing `maintenance/policy.md` and
`maintenance/history.md`. Identify the current target and related common policies.
Record each evidenced decision once with a stable ID, dates and source references in
`evidence`. Mark a current-policy import as such and record only confirmed current clauses.
Check search by original name and current path, compare the policy and retrieved decisions
against the sources, and report gaps. Leave the source files in place.

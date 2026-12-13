# Repository Maintenance Guide

このリポジトリは、ローカルMCPサーバーを含むKnowledge Refinery Codex Pluginと、そのPython CLIを管理する。

## 本番vaultと開発環境

- このリポジトリの開発で得た知見は、導入済みのリリース版Plugin・CLIを使い、Pluginの運用指示に従って中央vaultの `knowledge-refinery` projectで検索・記録する。リポジトリのルートで `knowledge-refinery project status --json` を実行し、`ready`、`enabled`、`vault_match` がすべてtrueの場合だけ利用する。
- 開発中のCLI・MCP・hookの検証には、[開発手順](docs/development.md#test-vault)に従って一時repo・一時vault・専用の `REFINERY_CONFIG` を使う。親環境の `REFINERY_VAULT` を引き継がず、本番vaultやこのリポジトリの登録設定をテスト対象にしない。

## Source of truth

- Plugin manifestは `.codex-plugin/plugin.json`、MCP起動設定は `.mcp.json` を正とする。
- Skillsの本文と固定のSessionStart hook（`hooks/hooks.json`）はCodexとClaude Codeで共有する。可変hookの登録は、ホストごとのMCPサーバー名に合わせて `hooks/context.codex.json` と `.claude-plugin/context-hooks.json` に置く。
- 配布するSkillは `skills/` 配下を正とする。
- 配布Skill共通の実行・承認・完了条件は `skills/operating-rules.md` に置き、各 `SKILL.md` から読み込む。この `AGENTS.md` 自体は開発repoの規約であり、利用repoのmanaged blockには使わない。
- MCP toolsは `src/knowledge_refinery/mcp_server.py`、experience/memoryのドメイン処理は `experience_ops.py`、中央vault管理は `vault_ops.py` に置く。
- 引き継ぎのsnapshotとライフタイムは `handoff_ops.py` に置き、通常のナレッジ検索から分離する。
- 配布する運用指示は `src/knowledge_refinery/data/agents.jp.md` と `agents.en.md` で管理する。固定のSessionStart hookは日本語版を読み、任意のAGENTS managed blockも同じテンプレートを使う。
- READMEから辿る `docs/agent-workflow.md` と `docs/agents-guidance-examples.md` は、上記の運用指示と同期させる。

## Change rules

- MCP toolの名前、引数、戻り値を変更した場合は、該当する配布Skill、README、`tests/test_mcp_server.py` も更新する。
- experience/memoryのYAML schemaを変更した場合は、検索、validation、README、テストを同時に更新する。
- 利用repoへSkillをコピーする設計へ戻さない。SkillはPluginから提供する。
- `.refinery` symlinkを必須にしない。利用repoの必須設定は `.refinery.yaml` の `project_id` とする。
- プロダクトGitと中央refinery Gitのライフサイクルを分離する。

## Verification

変更後は次を実行する。

```bash
bash scripts/validate.sh
```

スクリプトは `CODEX_HOME` を参照し、未設定の場合は `~/.codex` を使う。
必須検証が通った後の再実行・範囲拡大は、新しい変更、失敗、具体的な未解決リスクがある場合だけ行う。
指示の変更では影響する発動・承認・完了判断を少数の代表ケースで確認し、実モデルでの試験と静的レビューを区別する。

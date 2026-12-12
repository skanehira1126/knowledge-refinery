# トラブルシューティング

定期棚卸しと復旧の標準手順は[ナレッジ運用](knowledge-operations.md)も参照してください。

まず対象repoのrootで絶対パスを取得し、機械可読の診断を実行します。

```bash
PROJECT_ROOT="$(git rev-parse --show-toplevel)"
knowledge-refinery doctor --target "$PROJECT_ROOT" --json
```

## active vaultがない

```bash
REFINERY_VAULT="${HOME}/knowledge-refinery-vault"  # 実際のvault保存先へ変更
knowledge-refinery vault configure --root "$REFINERY_VAULT"
```

markerがない場合は `vault init` を実行します。

## repoがdisabled

```bash
knowledge-refinery project enable --target "$PROJECT_ROOT"
```

OFFのまま使うことはできません。MCPもserver側で拒否します。disabledは正常なopt-outなので、利用者が明示的に再有効化を望んだ場合だけこのコマンドを実行します。

## PluginとCLIのversionが違う

`refinery_info.version` を `MCP_VERSION` に設定し、`knowledge-refinery doctor --target "$PROJECT_ROOT" --mcp-version "$MCP_VERSION"` へ渡します。この値は接続中のMCPサーバーの版です。SessionStart hook の通知には Plugin が必要とする版と PATH 上の CLI の版が表示されます。両方を同じリリースに揃え、ホストを再起動してください。

## `vault_registered: false`

active vaultが正しいか確認し、初回登録なら `project setup`、既存設定の復帰なら `project enable --vault ...` を実行します。

## MCPが表示されない

1. Pluginがinstall/enabledか確認する。
2. ホストを起動する環境で `knowledge-refinery --version` を実行する。
3. marketplaceをupgradeし、Pluginを再installする。
4. 新しいtask/sessionを開く。

```bash
codex plugin marketplace upgrade knowledge-refinery
```

`doctor` の `mcp_runtime: ok` はローカルserver moduleが起動可能であることを示しますが、Codex側でPluginがinstall/enabledかは判定しません。MCPが表示されない場合は必ずPlugin settingsも確認します。

## CLIが見つからない

SessionStart hook が CLI を見つけられない場合は、インストール先がホストの PATH に含まれるか確認します。初めて導入する場合は次を実行します。

```bash
uv tool install git+https://github.com/skanehira1126/knowledge-refinery.git
uv tool dir --bin
```

`uv tool dir --bin` の出力がCodex と Claude Code を起動する環境の PATH に含まれることを確認します。

## validationエラー

`knowledge-refinery doctor --target "$PROJECT_ROOT" --json`のvalidation errors、または
`refinery_validate`の`path`と`error`を確認します。shared memoryではqualified source、
distinct project数、参照experienceの存在を優先的に確認します。

検索は不正文書を隔離して正常文書を返します。既知の文書が見つからず破損が疑われる場合や、
exact getが不正文書を報告する場合は `refinery_validate` を実行してください。結果が少ないだけなら、
まず検索語やscopeを確認し、通常検索を毎回vault全体の監査へ広げません。

エージェントへ復旧を依頼する場合は`$refinery-maintenance`で対象を指定します。既存memoryは
根拠を確認して修正・アーカイブし、結果を読み戻します。knowledge文書を削除するときは対象を示して明示承認を得ます。

## disabledなのにdoctorが成功する

`enabled: false`は意図的なhealthy opt-outです。doctorはdisabled自体を破損として扱いません。
`project.state: disabled`の間、repo-scoped MCP toolsが検索・書き込みを拒否するのは正常です。
再有効化は利用者が明示的に望んだ場合だけ行います。

再開するには次を実行します。固定hookは次の新規開始時・圧縮後から運用指示を届けます。

```bash
knowledge-refinery project enable --target "$PROJECT_ROOT"
```

ファイル内のmanaged blockも復帰させる場合は`--agents`を付けます。Codexで固定指示が届かない
場合は、`/hooks`で`context guidance-hook`が信頼済み・有効かを確認してください。

## setup再実行でmetadata差分を拒否された

設定済みrepoでは、setupへ明示したname、summary、tag、technologyを黙って無視しません。
現在値と異なる場合は、現在revisionを取得してmetadata updateを使います。

```bash
knowledge-refinery project metadata show --target "$PROJECT_ROOT" --json
knowledge-refinery project metadata update \
  --target "$PROJECT_ROOT" \
  --summary "更新後の概要" \
  --expected-updated-at "取得したupdated_at"
```

## 意図せずactive vaultを切り替えた

`vault init`、`vault configure`、`project setup --vault`、明示的な`project enable --vault`は
ユーザー設定を更新します。`REFINERY_VAULT` が設定されている場合はその値が優先されるため、
環境変数を解除するか元のパスに変更してから、設定を戻します。

```bash
knowledge-refinery vault configure --root "/absolute/path/to/original-vault"
```

切り替え後は、対象repoごとに`project status`を実行して`active_vault`と
`vault_match`を確認します。

## repoとactive vaultのIDが一致しない

`project status --json`の`configured_vault_id`と`active_vault_id`が異なる場合、そのrepoは
別vaultへbindされています。同じ`project_id`がactive vaultにあってもMCPは接続しません。
意図したvaultへ`vault configure`で戻してください。別vaultへ付け替える操作はknowledge混在に
つながるため、`.refinery.local.yaml`を手編集しません。

## 旧設定にvault IDがない {#legacy-vault-id}

旧versionのmarkerまたはrepoの`.refinery.local.yaml`に`vault_id`がない場合、statusはreadyに
なりません。新しいcloneでもlocal fileは意図的に引き継がれません。対象vaultとrepoの対応を
確認したうえで、次を明示実行して同じIDへbindします。

```bash
knowledge-refinery vault init --root "$REFINERY_VAULT"
knowledge-refinery project setup --target "$PROJECT_ROOT" --vault "$REFINERY_VAULT"
```

disabled repoはsetupで暗黙enableしないため、利用者が再開を明示した場合だけ2行目を
`project enable --target "$PROJECT_ROOT" --vault "$REFINERY_VAULT"`へ置き換えます。

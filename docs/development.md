# 開発・リリース

## 本番vaultと検証用vaultを分ける {#test-vault}

このリポジトリで得た知見は、リリース版のPluginとCLIを使って中央vaultの
`knowledge-refinery` projectに記録します。開発中のCLI・MCP・hookは一時環境で検証します。

`vault init` と `project setup` は指定したvaultをユーザー設定に保存します。一時vaultを指定するだけでは
他のリポジトリの接続先も切り替わります。次の例をリポジトリのルートから実行すると、サブシェル内だけで
設定ファイルと作業ディレクトリを切り替え、設定より優先される `REFINERY_VAULT` も解除できます。

```bash
(
  set -eu
  checkout="$(pwd -P)"
  work="$(mktemp -d)"
  unset REFINERY_VAULT
  export REFINERY_CONFIG="$work/config.yaml"
  mkdir "$work/repo"
  cd "$work/repo"
  uv run --project "$checkout" knowledge-refinery vault init --root "$work/vault"
  uv run --project "$checkout" knowledge-refinery project setup --vault "$work/vault" --project-id example
  uv run --project "$checkout" knowledge-refinery project status --json
)
```

MCPやhookを検証するときは、上のサブシェル内で開発版を起動します。普段のホストに接続済みの
MCPには、この一時設定は反映されません。pytestではテストごとに作業ディレクトリと設定を分離します。

## Sidebar App を開発する

`ui/sidebar` の TypeScript と CSS が編集元です。開発には Node.js 24 と npm を使います。リポジトリのルートで `uv sync --extra dev --extra docs` を実行してから次を実行します。

```bash
cd ui/sidebar
npm ci
npm run build
npx playwright install chromium
npm test
```

`src/knowledge_refinery/data/sidebar/index.html` の再生成結果もコミットします。CI は再ビルド差分と wheel の同梱内容を確認します。
ブラウザテストでは一時 vault と2つの一時 repo を作成し、ホストを模した iframe の親ウィンドウが
開発版の stdio MCP にリクエストを渡します。

配布前にデスクトップでも別途確認します。一時環境の CLI・設定だけを使うローカルプラグインを読み込み、
サイドバー項目、引き継ぎの表示、未送信の新規下書きとホスト再起動後の再表示を確認してください。
開発版の接続先と通常の導入先を混在させないでください。

## 検証

```bash
bash scripts/validate.sh
```

このscriptは次を実行します。

- Ruff、Mypy、Pytest（tox）
- `mkdocs build --strict`
- 配布構成とPlugin/Python versionの整合性検査
- Codex CLIの `app-server` によるローカルmarketplaceの読み込み。独立した一時環境で `plugin/read` を呼び、5つのhook・MCPサーバー・配布Skillの登録を確認する
- 配布Skillの検証

Claude Code の marketplace はリポジトリルートを配布し、更新の識別には Git commit を使います。
`claude plugin validate .` で manifest と構成を、インストール後は
`claude plugin details knowledge-refinery@knowledge-refinery` と `claude mcp list` で読み込みを確認できます。

`CODEX_HOME` が未設定の場合は `~/.codex` を使います。
ローカルのpytestは選択中のPythonで実行し、CIではPython 3.11・3.12・3.13・3.14を検証します。
最低対応はPython 3.11で、`requires-python`、Ruff、Mypyの基準も3.11です。

## dependency更新

このrepositoryはlibrary/pluginとして複数のPython環境で解決できることを優先し、`uv.lock`を
version管理しません。dependencyを変更したときは次を実行し、宣言されたversion範囲から
環境を再構築して検証します。

```bash
uv sync --extra dev --extra docs
uv run tox
```

## Plugin更新の確認

```bash
codex plugin marketplace upgrade knowledge-refinery
```

GitHub から uv で導入した CLI は、Plugin とあわせて `uv tool upgrade knowledge-refinery` で更新します。
開発版の確認には上記の一時環境を使い、普段のホストが参照するCLIはリリース版のままにします。

ローカルmarketplaceで反映を確認する場合も、Pluginを再installして新しいtaskを開きます。manifest、MCP tool名・引数・戻り値、YAML schemaを変更した場合はREADME、Skills、docs、テストを同時に更新します。

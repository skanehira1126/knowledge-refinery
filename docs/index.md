# Knowledge Refinery

Codexで得た開発経験を、次の判断に使えるナレッジへ変えるためのPluginです。
試行を`experience`として残し、繰り返し使える原則を`memory`へ育てます。保存先は
プロダクトrepoから独立したローカル中央vaultです。

<div class="grid cards" markdown>

-   **初めて使う**

    ---

    CLI とプラグインをインストールし、`refinery-project` に中央vaultと利用先リポジトリの設定を依頼します。

    [インストールと初期設定 →](getting-started.md)

-   **エージェントに依頼する**

    ---

    通常の作業で記録される条件と、検索・記録を直接依頼する例を確認します。

    [自動運用と依頼例 →](agent-workflow.md)

-   **仕組みを理解する**

    ---

    Experience、project memory、shared memoryの役割と検索順序を理解します。

    [ナレッジモデルと検索 →](knowledge-model.md)

-   **安全に運用する**

    ---

    Validation、revision競合、Git、バックアップの標準手順を確認します。

    [ナレッジの保守 →](knowledge-operations.md)

</div>

## 何を解決するか

| 課題 | Knowledge Refineryでの扱い |
|---|---|
| 失敗や不採用案が会話の外へ消える | 評価可能な試行を`experience`として残す |
| 過去の記録が増えて探せない | タグ、全文、状態、confidenceで検索する |
| 一度の発見を一般則と誤認する | 試行と再利用可能な`memory`を分ける |
| repo固有の知見と汎用知見が混ざる | `project memory`と`shared memory`を分ける |
| プロダクトの履歴へ運用記録が混ざる | 中央vaultを独立したGit lifecycleで管理する |
| 新しいチャットで作業を仕切り直したい | 明示呼び出しで[handoff](handoffs.md)を保存し、最新の成果物と照合して再開する |

## ナレッジが育つ流れ

```mermaid
flowchart LR
    W["開発・調査"] --> E["Experience<br/>意味のある試行"]
    E --> P["Project memory<br/>repo内の原則"]
    P --> S["Shared memory<br/>複数repoの原則"]
    P --> N["次の作業で検索"]
    S --> N
```

すべてのexperienceをmemoryへ昇格させるわけではありません。根拠、適用条件、限界を確認し、
繰り返し使えるものだけをmemoryにします。詳しい判断規則は
[ナレッジモデルと検索](knowledge-model.md)を参照してください。

!!! important "安全上の境界"
    CLIとMCPはvaultのGit初期化、commit、push、backupを自動実行しません。secret、credential、
    個人情報、顧客データもknowledgeへ保存しません。
    Knowledge Refinery自体の開発では、日常の知見を記録する中央vaultと、
    [動作確認用の一時vault](development.md#test-vault)を分けます。

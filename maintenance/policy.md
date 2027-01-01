# Knowledge Refinery の保守方針

複数のプロジェクトで作業する開発者とエージェントが、以前に何を試し、どの条件で何が分かったかを次の判断に使えるようにする。試行と原則はプロダクトのGitから独立した中央vaultに保存する。課題、引き継ぎ、セッション分析には、それぞれの利用目的に合った参照範囲と寿命を持たせる。

## 設計で優先すること

- vaultの情報を扱うエージェントには、対象と操作に対応するローカルMCPツールを標準の入口とする。CLIに固有の操作は明示し、読み戻しまで同じvaultを使う。現行の対応範囲は[MCPツール定義](../src/knowledge_refinery/mcp_server.py)で確認できる。
- 保存件数より、次の判断に使える根拠を優先する。試行の結果・限界から原則を裏づけ、後から反例が出たときも出典をたどれるようにする。
- 依頼の範囲とアクセス経路を保つ。たとえば検索依頼は結果の返却で完了し、無効化されたrepoの設定も尊重する。実行時の承認・検証条件の正本は[共通実行ルール](../skills/operating-rules.md)に置く。

## スキルの分担

| スキル | 誰のどの判断・作業を助けるか |
|---|---|
| [refinery-project](../skills/refinery-project/SKILL.md) | 利用repoの管理者が、接続先と登録状態を確かめ、導入・設定変更・診断を行う。 |
| [refinery-experience](../skills/refinery-experience/SKILL.md) | 開発者が既存の知見を探し、今回の試行に次回も使える結果があれば証拠とともに残す。 |
| [refinery-memory](../skills/refinery-memory/SKILL.md) | 開発者が複数の試行から適用条件のある原則を導き、証拠の変化に応じて改訂・統合・アーカイブする。 |
| [refinery-curate-context](../skills/refinery-curate-context/SKILL.md) | 後続のエージェントが特定の場面で必要とする、確認済みのプロジェクト前提をhookで届ける。 |
| [refinery-instructions](../skills/refinery-instructions/SKILL.md) | 指示を変更する人がSkill名やパスから現行方針と理由を辿り、変更後に判断と根拠を残す。 |
| [refinery-maintenance](../skills/refinery-maintenance/SKILL.md) | vaultの管理者が既存記録の品質を監査し、指定範囲を修復する。試行・原則の本文修正はそれぞれの担当に委ねる。 |
| [refinery-issue](../skills/refinery-issue/SKILL.md) | 課題の担当者がvault内のTODO、所属プロジェクト、完了条件と進捗を管理する。 |
| [refinery-handoff](../skills/refinery-handoff/SKILL.md) | 特定の作業を別チャットで続ける人が、途中状態を保存し、現物と照合して再開・整理する。 |
| [refinery-review-session](../skills/refinery-review-session/SKILL.md) | 終了したCodexセッションを振り返る人が、実行・結果・スキル読込の証拠を日本語レポートにまとめる。 |
| [refinery-propose-improvements](../skills/refinery-propose-improvements/SKILL.md) | 作業手順の改善を判断する人が、分析レポートから既存機能の利用、変更、新設、見送りを比較する。 |

## 新しいスキルの採否

まず、依頼者・開始条件・成果物・完了条件を上表の担当と照合する。同じ依頼を同じ成果物で完了できるなら、そのスキルの手順や条件付き参照を拡張する。MCPツールが一つ増えただけなら、それを使って成果を届ける既存スキルが受け持てる。

独立させる根拠は、利用者が別に依頼できる目的と完了条件があり、既存スキルに含めると参照範囲や書き込みの意味が変わること。たとえば、終了セッションの観測と改善案の採用判断は別々に完了できるため、レポートを受け渡し点とする。

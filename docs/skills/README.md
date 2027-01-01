# Skills

次の10 skillsで構成します。

- `refinery-project`: repoの導入、有効化、無効化、診断
- `refinery-experience`: 過去のナレッジ検索と、意味のある試行のexperience記録。検索のみなら書き込まない
- `refinery-memory`: 原則2件以上の反復根拠からproject memoryを抽出し、承認された候補だけをshared memoryへ昇格
- [refinery-instructions](refinery-instructions.md) でLLM向けファイルの方針と変更経緯を検索・記録
- `refinery-maintenance`: 定期棚卸し、vault品質監査、指定対象のナレッジ修復
- `refinery-handoff`: 明示呼び出しによる作業の引き継ぎの作成・再開・整理
- `refinery-issue`: vault単位の課題・TODOの作成、一覧、進捗更新、project紐付け、タグ管理
- `refinery-curate-context` は特定のhookで繰り返し必要になるprojectの前提を、根拠の変化に合わせて更新する。[使い方](refinery-curate-context.md)
- [`refinery-review-session`](refinery-review-session.md): 明示呼び出しで終了済みセッションを解析
- [`refinery-propose-improvements`](refinery-propose-improvements.md): 明示呼び出しでレポートから改善先を比較

旧 `session/raw/flow/review/stock` フローはV2の配布対象ではありません。プロダクトGitの採否と経験の価値を分離し、中央refinery repoへ直接記録します。

ナレッジ検索は現在project memoryとshared memory、現在project experience、selected project、vault全体の
順に探索範囲を広げます。statusとconfidenceは[共通の決定表](../knowledge-model.md#status-confidence)を使い、
secret、credential、access token、個人情報、顧客data、未redact logをvaultへ保存しません。

各Skillは`skills/operating-rules.md`の共通実行条件を読みます。設定診断は
`refinery-project`、原則抽出は`refinery-memory`、日次棚卸しやvault品質監査は
`refinery-maintenance`が担当し、通常の開発レビューや単発の記録確認をvault監査へ広げません。

自動運用では、過去の知識が今回の判断に役立つときに検索します。機械的な修正では省略し、
明示された検索依頼には応じます。検索時には記録手順を読まず、experience保存・導入の詳細は、各Skillから必要な参照ファイルだけを読みます。

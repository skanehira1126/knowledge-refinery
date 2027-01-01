# AGENTS.md追記サンプル

通常は、登録済みで有効なrepoの新規開始時と圧縮後にPluginの固定hookが共通の運用指示を届けます。
同じ指示をrepoのファイルにも置きたい場合は、次のように指定します。

```bash
knowledge-refinery project setup \
  --target "$PROJECT_ROOT" \
  --vault "$REFINERY_VAULT" \
  --project-id my-project \
  --agents
```

`--agents` は共通の運用指示をmanaged blockとして追加します。以下のサンプルは作業領域に固有の補足です。
ファイルで管理する項目はmanaged blockの外側へ置くと、`update-agents-md`実行時にも保持されます。
スキーマの管理元など、エージェントに更新を任せたい前提は、その場面の[projectのhook本文](skills/refinery-curate-context.md)に載せられます。

以下の例にも[書き込みと確認の境界](agent-workflow.md#write-approval-boundary)が適用されます。
検索・診断・提案のみの依頼では記録せず、disabledや未準備ならrefinery操作だけを見送ります。
`AGENTS.override.md`が同じdirectoryにある場合はCodexがそちらを優先するため、追記だけで
`AGENTS.md`が読み込まれたとは判断しません。利用repoの有効な指示と矛盾しない配置を確認してください。

自動検索は、過去の知識が今回の判断に役立つときに行います。以下の検索項目もこの条件で使い、
typo・書式変更などの機械的な作業には適用しません。同じ問いと根拠の結果は再利用します。
experienceとmemoryの住所は登録済みの `domain/` 配下から1件選びます。記録に必要なタグは既存のツリー配下で追加でき、新しい最上位タグには利用者の明示承認が必要です。
記録形式、status・confidence、更新引数の詳細はPlugin Skillに任せ、利用repoへ複製しません。
過去の原則を採用・見送りした経験も記録の対象です。新しい根拠で既存原則の適用範囲が変われば、`refinery-memory`で同じIDを改訂します。前提が失われた原則は理由を残してアーカイブします。
handoffの作成・再開・整理は`$refinery-handoff`（Claude Code では `/knowledge-refinery:refinery-handoff`）の明示呼び出し専用であり、以下の自動運用例には含めません。

## 指示ファイルの保守

標準の運用指示で、編集前の確認と意味のある変更後の記録が有効になります。チーム固有の対象と判断基準を補う例です。

```markdown
- 公開用のSkillとプロンプトを編集する前に、refinery-instructionsで共通方針と変更理由を調べる。承認範囲に関する制約は、導入理由と反例を確認してから変更する。
- 同じ判断で複数の指示を変更した場合、対象と理由を一件にまとめる。確認した恒久方針だけを更新する。
```

検索・監査だけの場合は書き込みません。実ファイルの棚卸しは利用repoで行います。廃止・統合する原文がvault Gitから復元できなければ対象ごとに承認を得ます。[指示履歴の運用](skills/refinery-instructions.md)

## データ分析

```markdown
## Knowledge Refinery: データ分析

- 指標の定義、対象期間、母集団、除外条件の判断に過去の知識が役立つ場合、関連するmemoryとexperienceを検索する。
- SQL、notebook、集計結果、グラフなど、結論を再検証できる参照をevidenceとして残す。
- 仮説が外れた分析、差が出なかった比較、データ品質上の制約も、次の分析で再利用できる場合はexperienceに記録する。
- 指標定義や集計条件を変更した場合は、旧定義との差分と判断理由を記録する。
- 相関を因果として扱わず、確認できた事実、解釈、未検証の仮説を分けて記述する。
```

## アプリケーション開発

```markdown
## Knowledge Refinery: アプリケーション開発

- 対象機能、利用技術、既知の障害、設計判断に過去の知識が役立つ場合、関連するmemoryとexperienceを検索する。
- APIやschemaの変更、ライブラリ選定、設計案の比較では、採用案だけでなく不採用案とtrade-offもexperienceに残す。
- test結果、benchmark、再現手順、関連するdiffやcommitを、判断を裏付けるevidenceとして記録する。
- 一時的な回避策と恒久対応を区別し、残る制約やfollow-upを明記する。
- repo固有の実装規約はproject memoryに置き、独立した2 project以上の根拠を持つ原則は候補と適用範囲を提示し、利用者の明示承認後にshared memoryへ昇格する。
```

## 障害調査・運用

```markdown
## Knowledge Refinery: 障害調査・運用

- 症状、error message、対象component、直近の変更について過去の知見が診断に役立つ場合、関連するexperienceを検索する。
- timeline、観測事実、試した診断、否定できた原因、根本原因を分けてexperienceへ記録する。
- log、metric、trace、実行commandの結果は、機密情報を除去したうえで参照可能なevidenceとして残す。
- 復旧を優先した操作と再発防止策を区別し、未完了のfollow-upを明記する。
- 未確認の推測を確定事項としてmemoryへ抽出しない。
```

## 調査・プロトタイピング

```markdown
## Knowledge Refinery: 調査・プロトタイピング

- 類似技術、過去のprototype、既知の制約が今回の比較や調査に役立つ場合、関連するmemoryとexperienceを検索する。
- 比較条件と評価軸を先に定め、成功例だけでなく動かなかった手法や適用限界も記録する。
- prototypeの結果は、本番利用可能性が未確認であることを明示し、production-readyな結論と混同しない。
- 再現に必要なversion、設定、入力条件、測定結果をevidenceとして残す。
- 将来の採用判断に使える結論と、追加検証が必要な問いを分けて記述する。
```

## ドキュメント・仕様策定

```markdown
## Knowledge Refinery: ドキュメント・仕様策定

- 仕様の判断に過去の経緯が役立つ場合、関連する設計判断、利用者feedback、過去の変更理由を検索する。
- 用語定義、対象範囲、非目標、互換性への影響を明確にする。
- 採用した仕様だけでなく、議論した選択肢、不採用理由、未解決事項をexperienceに残す。
- 実装や運用で検証されていない内容は、確定した原則としてmemoryへ抽出しない。
- 仕様と実装が食い違った場合は、どちらを正としたか、その判断根拠も記録する。
```

## 組み合わせ方

複数の領域にまたがるrepoでは、サンプルを丸ごと重ねるのではなく、必要な項目だけを一つのsectionへ統合します。たとえば分析基盤の開発では、データ分析の「指標・母集団・集計条件」と、アプリケーション開発の「schema変更・test・trade-off」を組み合わせます。

プロジェクト独自のルールには、具体的な保存場所、実行command、evidenceの参照方法を加えると運用しやすくなります。一方、token、個人情報、顧客データなどの機密情報そのものはexperienceやevidenceへ記録しないでください。

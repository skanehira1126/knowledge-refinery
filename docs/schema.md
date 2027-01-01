# YAML schema

## vault marker

```yaml
schema_version: 2
managed_by: knowledge-refinery
cli_version: 0.11.0
vault_id: 0123456789abcdef0123456789abcdef
```

`schema_version`または`managed_by`が未対応の場合、CLIとMCPはvaultへの接続と書き込みを拒否します。
`vault_id`はvault作成時に生成する不変の32桁hex IDです。

## repo設定

```yaml
schema_version: 2
project_id: my-project
enabled: true
```

`.refinery.yaml`はversion管理でき、clone間でproject IDを共有します。vault固有のbindingは
version管理しない`.refinery.local.yaml`へ分離します。setupはこのfileを`.gitignore`へ追加します。

```yaml
schema_version: 1
vault_id: 0123456789abcdef0123456789abcdef
```

local側の`vault_id`は、同じ`project_id`を持つ別vaultへの誤接続を防ぎます。status/doctor/MCPは
active vaultとの一致を検証します。旧versionまたは新しいcloneでlocal bindingがない場合は、
[移行・binding手順](troubleshooting.md#legacy-vault-id)で明示的にbindします。

## project metadata

中央vaultの `projects/<project_id>/project.yaml` に保存します。

```yaml
schema_version: 1
project_id: my-project
name: My Project
summary: 顧客向けAPIを提供する
tags: [backend, customer-facing]
technologies: [Python, FastAPI]
created_at: '2026-07-17T00:00:00+00:00'
updated_at: '2026-07-17T00:10:00+00:00'
```

`project_id` はdirectory名と一致し、`name` は空にできません。`tags` は重複のない
lowercase kebab-caseにし、projectの目的や領域を表す値だけを入れます。技術名はtagへ重複させず
`technologies` に標準的な表記で保存し、大文字・小文字だけが異なる重複も禁止します。
更新時は現在の `updated_at` を使い、省略fieldは保持、空listを明示したfieldだけをclearします。

## experience

```yaml
schema_version: 2
experience_id: boruta-trial
project_id: my-project
title: Boruta検証
purpose: 特徴量を選択する
status: completed
recorded_at: '2026-07-14T00:00:00+00:00'
updated_at: '2026-07-14T00:10:00+00:00'
tags: [domain/ml]
evidence:
  - type: file
    path: notebooks/boruta.ipynb
    git_state: untracked
    retention: reference
related_experiences: []
supersedes: []
confidence: medium
```

`status` は次の意味で使います。

| 値 | 意味 |
|---|---|
| `completed` | 成否を問わず、試行が評価可能な結果へ到達した |
| `inconclusive` | 試行したが、根拠不足、矛盾、測定不能により問いへ答えられない |
| `abandoned` | blocker、cost、risk、前提崩壊により評価可能な結果の前に停止した |
| `superseded` | 保存済みの後続experienceがこの結論を置き換えた |

本文は「試したこと」「分かったこと」「微妙だった点・限界」「次の可能性」の4 headingを使い、
事実、解釈、限界、仮説を区別します。evidence typeは `file`、`git`、`mlflow`、`url`、`external`です。
Evidenceは参照だけを保存し、file内容を自動copyしません。`file`は`reference`、`git`は
`source`、`mlflow`・`url`・`external`は`external` retentionだけを受け付けます。
`file`と`git`のpathはrepository相対で`..`を含めません。fileの任意`git_state`は`tracked`、
`untracked`、`modified`、`staged`、`ignored`、`deleted`のいずれかです。typeごとに定義されて
いない追加fieldは拒否します。
`related_experiences`と`supersedes`は同じprojectの実在IDだけを参照し、自己参照、重複、
両listの重なりを拒否します。
secret、credential、access token、PII（個人情報）、顧客data、未redactの機密logはevidenceや本文へ保存しません。

## project memory

```yaml
schema_version: 2
memory_id: feature-selection
scope: project
project_id: my-project
status: active
title: 特徴量選択の原則
summary: 相関グループも確認する
source_experiences: [boruta-trial]
updated_at: '2026-07-14T00:20:00+00:00'
tags: [domain/ml]
confidence: medium
```

## shared memory

```yaml
schema_version: 2
memory_id: validate-feature-groups
scope: shared
project_id: null
status: active
title: 特徴量グループを検証する
summary: 個別特徴量だけでなく相関グループを比較する
source_experiences:
  - project-a/boruta-trial
  - project-b/permutation-trial
updated_at: '2026-07-14T00:30:00+00:00'
tags: [domain/ml]
confidence: high
```

shared sourceは必ずqualified IDで2件以上、distinct projectが2つ以上で、参照experienceが実在する必要があります。

Project memoryはschema上1件以上のsourceを受け付けますが、通常運用では反復または相補的な
2件以上を要求します。1件だけのmemoryは利用者の明示依頼がある場合に限り、scopeと未検証の限界を
本文へ書き、`confidence: high`を使用しません。Shared memoryはschema条件を満たしても自動作成せず、
候補内容と根拠を提示して利用者の明示承認を得ます。

### memoryのアーカイブ {#memory-archive}

`status`は`active`または`archived`で、省略した既存文書は`active`として読みます。アーカイブすると旧文書の本文・根拠を保ったまま`updated_at`を更新し、次の情報を保存します。

```yaml
status: archived
archive_reason: 版ごとの判定を後継の原則に統合した
superseded_by: blanks-by-format
```

`archive_reason`は空でない理由です。`superseded_by`は後継がある場合に指定し、同じscope・project内のID、`shared/ID`、または`project/PROJECT/ID`で参照します。後継のない取り下げではnullです。active文書の理由・後継は省略またはnullです。新しく張るリンクは実在するactiveな後継を指します。その後に後継もアーカイブされた場合は当時のリンクを保ちます。vaultのvalidationは参照先の欠落・自己参照・循環を検出します。

## confidence

`confidence`は省略可能で、省略時は未評価です。statusや試行の成否とは独立して選びます。

| 値 | Experience | Memory |
|---|---|---|
| `high` | 条件を明記した直接根拠が再現可能で、重要な未解決矛盾がない | stated scopeで反復または独立した直接根拠があり、重要な未解決反例がない |
| `medium` | 直接根拠はあるが、反復、coverage、適用範囲が限定的 | 複数の支持はあるが、coverage、独立性、適用範囲が限定的 |
| `low` | 部分的・間接的・再確認不能な根拠、または重要な未解決点がある | 予備的な支持、明示承認された1 source、または重要な競合・不確実性がある |

## revision付き更新

Experienceとmemoryの更新では、現在の`updated_at`を`expected_updated_at`へ渡します。
保存文書の`updated_at`とexperienceの`recorded_at`は必須で、timezone付きISO 8601にします。
optional fieldを省略すると現在値を保持します。evidenceと関係のlistは空listで消去できます。
confidenceのclearは`clear_confidence: true`で明示します。作成前にstable IDを決め、結果不明の
createをretryする前にexact getまたはID検索で保存済みか確認します。

## Knowledge tag

Experienceとmemoryの`tags`は、`/`で区切った1〜3階層です。各segmentは
lowercaseの英数字かhyphenを使い、空segment、重複tag、4階層以上は拒否します。
すべてのタグをマスターに登録し、`domain/<topic>` または `domain/<topic>/<detail>` をちょうど1件含めます。
`domain` 単体、住所の複数指定、`tags: []` は保存できません。順序は任意で、補助タグは複数指定できます。

```yaml
tags:
  - domain/ml/feature-selection
  - tech/python
```

住所は `tags` から取得します。文書のschemaは2のまま、ファイル名や保存先も変わりません。
project metadataの発見用タグ、issueのラベル、handoffにはこの条件を適用しません。

## Knowledge tag taxonomy {#knowledge-tag-taxonomy}

中央vault直下の `knowledge-tags.yaml` は全project共通です。`vault init` は初期の5軸を作成し、
既存のマスターは `--force` 指定時も保持します。各パスに空白だけでない説明と、ルート以外では
登録済みの親が必要です。利用件数は文書から集計します。

```yaml
schema_version: 2
updated_at: '2026-12-12T00:00:00+00:00'
tags:
  domain:
    description: 対象となる業務・知識領域
  artifact:
    description: 作成・変更した成果物の種類
  task:
    description: 実施した作業の種類
  tech:
    description: ナレッジ内で扱う技術
  issue:
    description: 発生した問題や障害の分類
  domain/ml:
    description: 機械学習モデルと分析手法
  domain/ml/feature-selection:
    description: 特徴量の選択手法と評価
  tech/python:
    description: Python言語と実行環境
```

登録・更新には直前の `taxonomy_updated_at` を使います。新しい最上位タグは利用者が
名称・意味・影響を明示承認した場合だけ追加します。追加したツリーは補助タグに使えます。

### 既存vaultの移行 {#tag-migration}

検索や参照による書き換えはありません。移行は対象vaultの変更を依頼されたときに行います。
マスターと文書の変更は別々に保存されます。

1. `refinery_validate` と `refinery_browse_knowledge_tags` でマスターの版、未登録の親、利用状況を確認します。ファイルがない場合は初期5軸が表示され、`taxonomy_updated_at` はnullです。最初のタグ登録時にrevisionを省略するとv2が作成されます。
2. v1では、未登録の親に説明を付けて上から順に登録します。既存の説明は引き継がれ、最後の親を補うとv2になります。親が揃っている場合は既存の説明1件を同じ内容で再保存します。各更新には直前のrevisionを使い、戻り値の `taxonomy_schema_version` が2になったことを確認します。[MCPでの登録](mcp.md#knowledge-tags)・[CLIでの登録](cli.md#knowledge-tags)
3. もう一度 `refinery_validate` で文書ごとの問題を確認します。既に使われているタグも、未定義なら意味と重複を確認して登録します。住所がない、または複数ある文書には本文に合う住所を1件選び、必要な補助タグとともに元のIDと最新revisionで保存します。アーカイブ済みの文書も検査対象です。
4. 対象を読み戻し、`refinery_validate` とvaultの差分を確認します。旧文書の本文や住所は自動で変更されません。検索では、住所を確定できない記録も `address: null` で取得できます。

## LLM向けファイルの方針と変更履歴 {#instructions}

中央vaultの `projects/<project_id>/instructions/` に必要になったファイルだけを作ります。両ファイルは `schema_version: 1`、`project_id`、`targets` を持ちます。IDには小文字英数字とハイフンを使い、先頭は英数字にします。ファイルがなければ初期状態として読み、壊れたYAML、重複キー、未知の版、projectの不一致、シンボリックリンクは拒否します。

### active.yaml

| キー | 意味 |
|---|---|
| `revision` | 初期値0の整数。対象・方針・履歴を一度に更新し、成功時に1増える |
| `targets` | 安定した対象IDごとに `kind`、`name`、リポジトリ相対の `paths`、任意の `parent_id`、観測済みのファイルごとの `hashes`（SHA-256） |
| `policies` | 方針を確認できたIDごとに現在の `body` と出典の `change_id` |
| `history` | 変更IDごとに `recorded_at`、当時の対象ID・Skill名・パスの組 `targets`、`change`、`reason`、再送照合用 `request_digest` |

`kind` は `plugin`、`skill`、`guidance`、`prompt`、`hook`、`agent`、`other` のいずれかです。履歴は任意の根拠 `evidence`、期待 `expected_behavior`、検証結果 `result`、関連ID `related_changes`、統合から保護する `protected`、方針の変更前後 `policy_changes` を持ちます。本文の文字数は変更内容・理由・期待・結果・根拠・方針差分の各値を改行でつないで数えます。

要約には期間 `period_start`・`period_end` と、元IDから復元可能なvaultのコミットIDへの対応 `sources` を残します。明示承認で復元不能な原文を整理した場合はnullです。再統合時も以前の元IDを引き継ぎ、元IDの重複、参照切れ、循環を検査します。現行方針の出典、共有・参照中の判断、保護対象と直近5件は統合しません。

### retired.yaml

`targets` の対象IDごとに `kind`、`name`、`paths`、旧名と旧パスを含む `aliases`、`retired_at`、`reason`、任意の `replaced_by` と `vault_commit` を残します。廃止済みIDは再利用しません。

廃止は同じロック内で先に `retired.yaml` を保存・照合し、次に `active.yaml` を置換します。両方に同じIDがあれば `operation_id`、`previous_revision`、`active_digest` で中断と競合を区別します。中断が確認できたら同じ操作を再送し、食い違う場合は上書きせず差分を確認します。復元時は `git -C "$REFINERY_VAULT" show <commit>:projects/<project_id>/instructions/active.yaml` で当時の版を読み、必要なIDだけを照合します。現在のファイル全体を過去の版で上書きしません。

[入力例と更新契約](mcp.md#instructions)

## Handoff {#handoff}

保存先は`projects/<project_id>/handoffs/<handoff_id>.md`です。handoff固有のschema versionは1で、
既存のexperience／memoryとvaultのschema versionは変更しません。

```yaml
schema_version: 1
handoff_id: search-fix-02
project_id: example-project
task_id: search-fix
title: 検索の不具合修正
goal: 検索結果の欠落を直す
done_when: 再現ケースの回帰テストが通る
status: active
created_at: '2026-09-15T10:00:00+00:00'
updated_at: '2026-09-15T10:00:00+00:00'
archived_at: null
supersedes: search-fix-01
superseded_by: null
```

`handoff_id`と`task_id`はlowercase slugです。`project_id`とファイル名は保存先に一致する必要があります。
`title`、`goal`、`done_when`、Markdown本文は空にできません。本文には現在の成果物と作業状態、
確認済みの事実、未検証の仮説、未解決事項、関連experience／memory IDを記録します。
参照IDは本文でscopeを明記して保持し、schemaがknowledgeへの参照を自動検証することはありません。

`status`は`active`または`archived`です。日時はtimezone付きのISO文字列で、
`created_at <= updated_at`を満たします。archivedでは`created_at <= archived_at <= updated_at`を満たし、
activeでは`archived_at`と`superseded_by`はnullです。
`supersedes`と`superseded_by`は同一projectの別handoff IDまたはnullです。
削除後のID参照は履歴として残るため、参照先の存在を必須にしません。

snapshotの内容は変更せず、新しいIDで置き換えます。状態の変更には取得した`updated_at`を使います。
有効期間と削除の扱いは[引き継ぎガイド](handoffs.md#lifetime)を参照してください。

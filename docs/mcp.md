# MCP tools

Pluginはローカルstdio MCPを起動します。repo-scoped toolsには`.refinery.yaml`の`project_id`ではなく、
現在repoの絶対パスを`project_path`として渡します。serverが`project_id`、`enabled`、project
metadata、repoとactive vaultの`vault_id`一致を検証します。

experienceとmemoryの検索語は `terms: ["語"]` で指定します。memoryのscopeは
`scopes: ["project", "shared"]` で選べます。条件を省略すると対象範囲の一覧を返します。
experience・memoryの検索と記録、タグ定義の更新、issue・handoffの一覧、指示履歴の全操作では、未定義の引数はエラーになります。
記録時のタグは `tags: ["domain/ml", "task/review"]`、handoff一覧の対象は `project_id` で指定します。

| Tool | 用途 | repo gate |
|---|---|---|
| `refinery_list_projects` | active vaultのproject metadata一覧 | 管理tool |
| `refinery_open_sidebar` | 引数なしでグローバル Sidebar App を開く | アプリ専用・読み取り |
| `refinery_sidebar_tag_inventory` | 全階層の定義と件数を1回の文書走査で取得 | アプリ専用・repo / vault context |
| `refinery_sidebar_project_status` | `project_path` に指定した repo ルートの絶対パスと連携状態を照合 | アプリ専用・読み取り |
| `refinery_info` | MCP package/schema versionとactive vault ID | 管理tool |
| `refinery_list_issues` | 任意の `project_id`・`status`・`tag` の全条件に一致するissueの一覧。更新順、履歴は省略 | active vault |
| `refinery_get_issue` | `issue_id` に対応する本文・完了条件・履歴・revision | active vault |
| `refinery_vault_status` | 開いたvaultを照合し保守contextを取得 | `vault_path` |
| `refinery_get_project_metadata` | 現在repoのproject metadata取得 | repo / vault context |
| `refinery_update_project_metadata` | project metadataのrevision付き更新 | repo / vault context |
| `refinery_list_contexts` | hookの配信先とrevisionの一覧 | repo / vault context |
| `refinery_get_context` | 配信先1件の本文とrevisionを取得 | repo / vault context |
| `refinery_deliver_context` | ホストのhookイベントに対応する本文を配信 | `cwd`, `target` |
| `refinery_update_context` | 配信本文を作成・更新・解除 | repo / vault context |
| `refinery_browse_knowledge_tags` | 指定した親tagと直下の子を説明・利用件数付きで取得 | repo / vault context |
| `refinery_search_knowledge_tags` | tag pathと説明を語句検索 | repo / vault context |
| `refinery_tag_merge_status` | 中断した処理または直近の統合の状態と処理 ID を取得 | アプリ専用・中央 vault |
| `refinery_preview_tag_merge` | 末端タグの統合差分と停止理由を取得 | アプリ専用・中央 vault |
| `refinery_apply_tag_merge` | 確認した差分を再照合して統合 | アプリ専用・中央 vault |
| `refinery_undo_tag_merge` | 直近の統合を取り消すか、中断した処理を復旧 | アプリ専用・中央 vault |
| `refinery_update_tag_description` | tag説明のrevision付き登録・更新 | repo / vault context |
| `refinery_search_experiences` | experienceの構造化/全文検索 | repo / vault context |
| `refinery_get_experience` | experience IDまたは`project-id/experience-id`の本文取得 | repo / vault context |
| `refinery_record_experience` | experienceの作成・revision付き更新 | repo / vault context |
| `refinery_search_memory` | project/shared memory検索 | repo / vault context |
| `refinery_get_memory` | scopeとIDを指定したmemory本文取得 | repo / vault context |
| `refinery_record_memory` | project/shared memoryの作成・revision付き更新 | repo / vault context |
| `refinery_archive_memory` | 確認済みのmemoryを理由・任意の後継参照とともにアーカイブ | repo / vault context |
| `refinery_list_instruction_targets` | 現役・廃止済みの対象を旧名や相対パスを含めて検索 | repo / project指定のvault context |
| `refinery_get_instruction_policy` | 対象と親の方針を出典別に取得 | 同上 |
| `refinery_search_instruction_history` | 変更理由を対象と検索語で絞り込む | 同上 |
| `refinery_get_instruction_change` | 変更IDから詳細または統合後の要約を取得 | 同上 |
| `refinery_record_instruction_change` | 対象の登録・方針更新・変更理由の保存 | 同上 |
| `refinery_review_instructions` | 保存済みの指示の検査と統合候補の集計 | 同上 |
| `refinery_compact_instruction_history` | 指定した履歴を要約し元IDを維持 | 同上 |
| `refinery_retire_instruction_target` | 廃止理由の保存と専用履歴の整理 | 同上 |
| `refinery_create_handoff` | 引き継ぎsnapshotの作成と旧版のアーカイブ | `project_path` |
| `refinery_list_handoffs` | 全projectまたは指定projectの引き継ぎmetadata一覧 | vault参照（任意の`project_id`） |
| `refinery_get_handoff` | project IDと引き継ぎIDによる取得 | vault参照（`project_id`） |
| `refinery_archive_handoff` | revisionを指定した引き継ぎのアーカイブ | `project_path` |
| `refinery_delete_handoff` | revisionを指定したarchived引き継ぎ1件の削除 | `project_path` |
| `refinery_validate` | active vaultのYAML、provenance、指示履歴の参照と中断状態を検証 | 管理tool |

## サイドバーの接続

`refinery_open_sidebar` は `{}` で呼び出し、サーバーの版だけを返します。
`ui://knowledge-refinery/sidebar-v1.html` は `text/html;profile=mcp-app` の単一リソースです。
[グローバル起動](https://developers.openai.com/plugins/build/extensions#sidebar-apps)の後、画面が必要なデータを MCP から取得します。
`refinery_sidebar_project_status` は `project_id`、`active_vault_id` と
`ready`、`enabled`、`vault_match` を返します。3項目がすべて true の場合だけ repo のナレッジを参照します。

`refinery_get_handoff` で選択した資料を再確認し、利用者の操作でだけ
[新しいチャットの下書き](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md#prompt-target-and-send-behavior)
を要求します。拡張の通知がないホストには `ui/message` を送りません。

## vaultを直接開く保守入口 {#vault-maintenance}

vaultの棚卸し・横断参照・修復では、vaultをprojectとして登録せずに管理できます。
通常のrepo操作は従来どおり`project_path`を使います。明示的なvault保守では
`refinery_vault_status(vault_path="/absolute/path/to/vault")`で取得した`vault_context`を使い、
`project_path: null`を明示します。戻り値は次の形です。

```json
{
  "ready": true,
  "version": "0.11.0",
  "vault_context": {
    "vault_path": "/absolute/path/to/vault",
    "vault_id": "0123456789abcdef0123456789abcdef",
    "project_id": null
  }
}
```

例のIDを転記せず、実際のstatus応答を使います。contextのpathは絶対パスかつactive vaultの
実パスと一致し、markerのIDも一致する必要があります。別directoryにコピーした同じIDのvault、
古いID、IDなしのlegacy vaultは拒否します。必要な移行やactive vault切り替えは別の設定操作です。
各toolは再検査し、`project_path`との併用、両contextの欠落を拒否します。
`refinery_list_projects`と`refinery_validate`も任意の`vault_context`を受け取り照合します。
両toolは引数なしなら従来どおりactive vault全体が対象です。

| 操作 | vault contextでの対象指定 |
|---|---|
| experience / memory検索 | `project_ids`、`all_projects: true`、またはcontext内の`project_id`。sharedのみなら`scopes: [shared]` |
| experience取得 | `source: project-id/experience-id`。contextにproject IDがあれば非修飾IDも可 |
| memory取得 | `scope`と`memory_id`。projectなら`project_id`またはcontext内のID、sharedならtoolの`project_id`は省略 |
| 指示履歴の全操作、project metadata取得・更新、hook本文の一覧・取得・更新、experience保存、project memory保存 | context内の`project_id`が必須。登録済みmetadataを検証 |
| shared memory保存 | `shared: true`。context内のproject IDは不要 |
| memoryのアーカイブ | 旧memoryの保存と同じscopeを指定。projectならcontext内の`project_id`、sharedなら`shared: true` |
| tag参照・検索 | context内の`project_id`または`all_projects: true` |
| tag説明の更新 | vault全体のtaxonomyを更新 |

保存先となるprojectは`refinery_list_projects`から選びます。たとえばstatusで返された
contextを`CONTEXT`とすると、MCP呼び出しの引数は次の形です。

```text
refinery_search_memory(project_path=null, vault_context=CONTEXT, scopes=["shared"])
refinery_search_experiences(project_path=null, vault_context=CONTEXT, project_ids=["project-a", "project-b"])
refinery_get_experience(project_path=null, vault_context=CONTEXT, source="project-a/trial")
refinery_get_memory(project_path=null, vault_context=CONTEXT, memory_id="principle", scope="shared")
```

このcontextは対象識別であり、ユーザー承認やOSのアクセス権を表すtokenではありません。
中央に保存済みの資料は、元repoが無効化・移動していても管理できます。repoの設定やopt-outは
変更せず、通常repoからの検索・記録が拒否された際の自動フォールバックには使いません。
shared memoryの新規作成・昇格とexperience・memoryの削除には承認が必要です。既存memoryの改訂・アーカイブでは根拠と現在のrevisionを確認します。
Knowledge削除toolは追加せず、handoffの作成・整理もrepo-scopedのままです。

## LLM向けファイルの方針と履歴 {#instructions}

`refinery_info` は `instruction_schema_version: 1` を返します。全8ツールが1 projectを扱います。利用repoでは `project_path` に絶対パスを渡します。明示的な中央保守では `project_path: null` と検証済みの `vault_context` に選択した `project_id` が必要です。中央で複数projectを確認するときは1件ずつ呼びます。

`refinery_list_instruction_targets` と `refinery_search_instruction_history` は `target_id`、`skill_name`、`file_name`（末尾名）、`file_path`（相対パス）の完全一致で絞り込みます。複数の条件は同じファイルに適用します。履歴は `terms` のすべての語を含むものを新しい順に返します。改名をまたぐ全履歴は検索したIDで辿れます。`refinery_get_instruction_policy` に `target_id` を渡すと、`policies` に固有方針と親の方針が出典付きで並びます。`refinery_get_instruction_change` に `change_id` を渡すと、統合済みでも `requested_id` と現在の `change_id` を確認できます。

`refinery_record_instruction_change` の初回入力例です。

```json
{
  "project_path": "/work/example",
  "expected_revision": 0,
  "change_id": "approve-publication",
  "targets": [
    {"target_id": "review", "skill_name": "review", "path": "skills/review/SKILL.md"},
    {"target_id": "publish", "skill_name": "publish", "path": "skills/publish/SKILL.md"}
  ],
  "change": "レビューと公開で承認条件をそろえた",
  "reason": "承認範囲を超える公開を防ぐため",
  "policies": {"publish": "承認済みの対象だけを公開する"}
}
```

- 各編集に `target_id` と `path` が必要です。`skill_name` はfrontmatterの値を使います。任意の `kind`、`name`、`parent_id`、`content_hash` を指定できます。親IDの省略は保持、nullは解除です。移動は `previous_path`、一部ファイルの除外は `removed: true` を使い、最終パスの削除は廃止操作で扱います。
- `policies` は変更対象IDから新しい方針全文への対応です。省略した方針は維持します。`evidence`、`expected_behavior`、`result`、`related_changes`、`protected` は任意です。後日の評価は別IDで元の判断に関連付けます。
- 戻り値の `target_ids`、`change_id`、`revision` を確認して読み戻します。同じIDと内容での再送は重複しません。更新時の `expected_revision` が古ければ現状と照合し直します。

`refinery_review_instructions` は登録パスの実体に触れず、`errors`、正常時の `revision` と対象ごとの `count`、`characters`、`candidate_ids` を返します。`refinery_validate` はvault全体で形式と参照関係も検査します。

- `refinery_compact_instruction_history` に `target_id`、候補の `change_ids`（2件以上）、新しい `summary_id`、経緯と例外を含む `summary`、`expected_revision` を渡します。
- `refinery_retire_instruction_target` に `target_id`、`reason`、一意の `operation_id`、`expected_revision`、任意の後継 `replaced_by` を渡します。依存する子があれば先に親との関係を見直します。`kept_history` は残った共有・参照中の履歴です。

両操作とも、復元を確認できればその場で原文を取り除きます。監査だけのときは呼びません。`status: approval_required` では未変更です。`affected` と `unrecoverable` を提示し、その範囲を利用者が明示承認した場合だけ、同じ引数に返された `approval_token` を追加して再実行します。トークンは確認対象を照合する値です。利用者の承認はSkillが確認します。[保存形式と復旧](schema.md#instructions)

## hook本文を更新する {#hook-context}

登録済みで有効なprojectでは、作業で確認できた前提をエージェントが該当するhookの本文に反映できます。
`refinery_list_contexts` は配信先と各revisionを返し、`refinery_get_context` は指定した配信先の
`target`、`body`、`revision` を返します。未設定なら本文とrevisionはどちらも `null` です。

```text
entry = refinery_get_context(project_path=PROJECT_ROOT, target="PreToolUse/apply_patch")
refinery_update_context(project_path=PROJECT_ROOT, target=entry.target,
    body="注文スキーマは sales-core が定義する。", expected_revision=entry.revision)
```

更新の戻り値は保存した本文とrevisionを含みます。新規作成では `expected_revision` を省略できます。
既存の本文を置き換えるときは取得時のrevisionを渡し、ほかの編集が先に入ったら再読します。
配信を解除するときは `body: null` と現在のrevisionを明示します。

次の該当イベントで、ホストが接続済みのMCPサーバーの `refinery_deliver_context(cwd, target)` を直接呼びます。
渡すのは作業ディレクトリの絶対パスと配信先の2項目です。返り値の `hookSpecificOutput` は
`hookEventName` と `additionalContext` を持ち、本文が空・未設定の場合や未登録・無効なrepoでは `{}` を返します。
有効なrepoとactive vaultの紐付けが不正な場合はエラーになります。[配信先の一覧](cli.md#context)

## 検索スコープ

デフォルトは現在projectです。まず現在project memoryとshared memory、次に現在project experienceを
検索します。ローカルの結果で足りない場合は、`refinery_list_projects`から選んだ
`project_ids`でbounded searchします。対象を合理的に限定できない場合だけ`all_projects: true`で
vault全体へ広げます。`project_ids`と`all_projects: true`は併用できず、併用時はエラーです。
memory検索ではどのproject scopeでもshared memoryを対象にします。既定は`active`だけです。`include_archived: true`で`archived`も含めます。検索結果の`status`で区別できます。

検索結果は共通して`project_id`、`id`、`title`、`kind`、`summary`、`status`、`scope`、
`confidence`、`tags`、`address`、`recorded_at`、`updated_at`、`path`を返し、対象外fieldはnullです。
Experienceの`summary`にはpurposeが入り、memoryだけが`scope`を持ちます。Memoryのexact getでは
pathを解析せず、`scope: project`なら結果の`project_id`を渡し、`scope: shared`なら
`project_id`を省略します。Shared memoryの更新では`shared: true`を維持します。

`statuses`は`completed`、`inconclusive`、`abandoned`、`superseded`、`confidences`は
`low`、`medium`、`high`、memoryの`scopes`は`project`、`shared`、`evidence_types`は
`file`、`git`、`mlflow`、`url`、`external`だけを受け付けます。未対応値やtypoは0件ではなく
入力エラーを返します。

### 住所と補助タグ {#knowledge-tags}

記録・改訂・アーカイブでは、登録済みの `domain/` 配下の住所が必ず1件必要です。ほかのツリーの登録済みタグは任意で複数使えます。更新時に `tags` を省略すると保持し、明示すれば全件置換します。`tags: []` は拒否されます。
検索結果の `address` はその文書の住所です。旧記録の住所が未確定の場合やマスターを検証できない場合はnullです。

Experienceとmemoryのtagは`/`区切りの最大3階層です。`tags: [domain/ml]`は
`domain/ml`と`domain/ml/feature-selection`の両方に一致します。複数tagはAND条件です。

tagは`refinery_search_knowledge_tags`の語句検索、または`refinery_browse_knowledge_tags`の階層参照で
意味を確認し、適切な既存tagを再利用します。確認済みのtagは、関連taxonomyが変わらなければ
再検索する必要はありません。階層を探索するときは`parent_tag`を省略してrootから始めるか、
既知の親tagを指定し、`has_children`を見ながら必要な枝を辿ります。browseの `parent` は指定したtag自身、
`tags` は直下の子です。親の指定を省略した場合と、指定先がマスターにも集計範囲にもない場合は
`parent` がnullです。各tagには説明、直指定の
`direct_count`、子孫を含む`document_count`、文書種別ごとの件数が含まれます。既定では現在
projectとshared memoryを集計し、`all_projects: true`で全projectへ広げます。memoryの件数には現役の原則を数えます。

`refinery_search_knowledge_tags`の`terms`はtag pathと説明に対する大文字小文字を区別しない
AND検索です。taxonomyに定義済みの未使用tagと、文書で使用済みだが説明が未定義のtagを
どちらも返します。後者は`description: null`、`defined: false`です。

サイドバーで棚卸しを選ぶと `refinery_sidebar_tag_inventory` が `terms: []` の TagSearchResult を返します。範囲は browse と同じです。利用0件はその範囲の集計結果で、削除の許可を意味しません。

browseとsearchは集計範囲全体の住所未確定件数 `unaddressed_count` と、読み取りに失敗した件数 `skipped_count` も返します。
`taxonomy_schema_version` はマスターの版です。`refinery_info.tag_taxonomy_schema_version` はサーバーが書き込む現行版です。
[件数の読み方](knowledge-model.md#knowledge-tag)・[v1からの移行](schema.md#tag-migration)

説明を保存するときはbrowseまたはsearchの`taxonomy_updated_at`を
`refinery_update_tag_description.expected_updated_at`へ渡します。taxonomyファイルがまだない
場合だけ省略できます。説明の更新はtagのrenameや文書側tagの変更を行いません。

新しいパスは親を先に登録します。既存ツリー配下の追加は、対象の記録が許可されていれば個別の承認は不要です。
新しい最上位タグは利用者の明示承認後に限り `approve_new_root: true` を渡します。既定値はfalseです。
`refinery_update_tag_description` は `tag`、`description`、最新の `taxonomy_updated_at` と `taxonomy_schema_version` を返します。

### サイドバーのタグ統合 {#tag-merge}

「タグ管理」で中央 vault を明示して開きます。4つの統合用ツールはいずれも
`project_path: null` と、`refinery_vault_status` から得た `project_id` 未指定の `vault_context` が必要です。
パスと vault ID はサーバーが照合します。

1. `refinery_preview_tag_merge` に同じ最上位分類の異なる登録済み末端タグを
   `source_tag`、`target_tag` として渡します。対象の ID・所属・変更前後のタグを `documents`、
   アーカイブ済みの参照を `archived`、停止理由を `blockers` に返します。
   読み取れない記録やアーカイブ済みの統合元参照があれば `confirmation_id` は null です。
2. 利用者が差分を確認したときだけ、同じ2つのタグと `confirmation_id` を
   `refinery_apply_tag_merge` に渡します。辞書、両タグの参照集合やファイル内容が変わった場合は再確認します。
   文書の重複タグを除いて付け替え、統合元への参照が消えたことを確認してから辞書を更新します。
   適用と取り消しの前後で `refinery_validate` のエラーを比較し、新たなエラーがあれば変更を戻します。
3. `refinery_tag_merge_status` は `state`（`none` / `interrupted` / `applied` / `undone`）を返します。
   取り消すときは対象を確認して `operation_id` を `refinery_undo_tag_merge` に渡します。
   統合直後の辞書と両タグの参照に変更がなければ、辞書定義を先に戻し、元のタグ配列を新しい版として復元します。

復旧用の変更前ファイルと処理状態は vault 直下の `.refinery-tag-merge/` に置きます。
このディレクトリは通常の検索と Git 追跡から除外し、直近の処理だけを保持します。
中断した書き込みは画面の「中断した処理を復旧」、または次のナレッジ・辞書書き込み時に戻します。
後からの編集を検出したときは復旧を中止します。対象ファイルと `pending.json` を退避して差分を確認してください。
外部エディタや旧版 CLI は書き込みのロックを共有しないため、統合中の同時編集は避けてください。

### 文書の取得と更新

shared memoryの根拠を読むときは `refinery_get_experience(project_path, "project-id/experience-id")` を使います。experienceまたはmemoryを更新するときは、直前の取得結果にある `updated_at` をそれぞれ `refinery_record_experience.expected_updated_at`、`refinery_record_memory.expected_updated_at` へ渡します。不一致は競合として拒否されます。record toolの戻り値にも次回更新用の `updated_at` が含まれます。

`refinery_archive_memory(project_path, memory_id, reason, expected_updated_at)`は更新したheaderを返します。後継がある場合は`superseded_by`、旧memoryがsharedなら`shared: true`を指定します。後継を先に保存・確認してから旧側をアーカイブします。`refinery_get_memory`で旧IDを読むと、当時の本文と`archive_reason`、任意の`superseded_by`を確認できます。内容のrevision付き更新でもアーカイブ状態を保ちます。[後継参照の形式](schema.md#memory-archive)

record toolの更新では、optional fieldの省略は現在値を保持します。evidenceや関係のlistは空listで消去し、confidenceは`clear_confidence: true`でclearします。createとupdateのどちらでも、
secret、credential、access token、PII（個人情報）、顧客data、未redactの機密logを渡してはいけません。

Experience作成前に、内容を表す安定したlowercase slugを`experience_id`へ指定します。createの
responseが得られず結果が不明な場合は、そのIDをexact getし、必要ならID検索してから、存在しない
ことを確認した場合だけretryします。自動生成IDのまま同じcreateをblind retryしません。

Experienceのstatusとexperience/memoryのconfidenceは
[決定表](knowledge-model.md#status-confidence)に従います。Project memoryは原則2件以上の
反復または相補的なsourceを使います。明示依頼による1 sourceの例外はscopeと限界を明記し、
confidenceをhighにできません。Shared memoryの新規作成・昇格は、2 project以上のschema条件に加え、
候補、scope、限界、反例、confidence、source IDを提示して利用者の明示承認を得る必要があります。

project metadataを更新するときは、`refinery_get_project_metadata` または
`refinery_list_projects` が返した現在の `updated_at` を
`refinery_update_project_metadata.expected_updated_at` に渡します。変更fieldだけを指定し、
省略fieldは保持されます。`tags: []` または `technologies: []` は該当listの明示clearです。
tagはlowercase kebab-caseで目的・領域を表し、技術名は `technologies` だけに保存します。
名前、概要、tag、利用技術にはsecret、ローカル絶対path、未確認の推測を保存しません。

検索とtag集計は破損文書を隔離して正常文書を返します。破損したtaxonomyや文書のpathと理由は管理tool `refinery_validate` で確認します。IDを指定するget toolは対象ファイルを直接読み、対象自身が不正な場合はエラーを返します。

`refinery_info.version` は接続中のMCPサーバーを起動したCLIパッケージのversionです。PATH上CLIの `knowledge-refinery doctor --mcp-version VERSION` へ渡し、不一致ならホストのPATHを確認し、CLI更新後にセッションを開き直します。

## 拒否条件

最初の5条件は通常のrepo contextに対する検査です。vault contextの対象識別・project指定は上記の契約に従います。

- `.refinery.yaml` がない。
- schemaまたはproject IDが不正。
- `enabled: false`。
- active vaultにproject領域がない。
- project metadataが不正。
- memoryのsource experienceが実在しない。
- アーカイブ理由が空、後継の欠落・自己参照・循環がある。
- shared memoryの根拠が2 project未満。

## 引き継ぎ専用tools {#handoff-tools}

handoffは通常のナレッジ検索から分離しています。一覧・取得はactive vaultの`project_id`を使い、
保存元repoのローカルパスや設定を必要としません。vault内のproject metadataと保存資料を検証します。
作成・アーカイブ・削除は`project_path`から有効状態・vault binding・project metadataを検証します。
`refinery_info`は`handoff_schema_version: 1`も返します。

| Tool | 必須引数 | 任意引数 |
|---|---|---|
| `refinery_create_handoff` | `project_path`, `title`, `goal`, `done_when`, `body` | `handoff_id`, `task_id`, `supersedes`, `expected_updated_at` |
| `refinery_list_handoffs` | なし | `project_id`, `include_archived=false`, `task_id`, `archived_before` |
| `refinery_get_handoff` | `project_id`, `handoff_id` | なし |
| `refinery_archive_handoff` | `project_path`, `handoff_id`, `expected_updated_at` | なし |
| `refinery_delete_handoff` | `project_path`, `handoff_id`, `expected_updated_at` | なし |

create/get/archiveは`{header, body, path}`を返し、pathはvault相対です。listは作成日時の新しい順に
`{header, path}`の配列を返し、本文は返しません。`task_id`は完全一致で絞り込みます。
`archived_before`はtimezone付きISO日時の排他的上限で、`include_archived: true`と併用すると
その日時より前にアーカイブした資料だけを返します。通常の一覧はactiveのみです。

listは`project_id`を省略すると全projectを対象にし、指定するとそのprojectに限定します。
getは`project_id`と`handoff_id`の組で特定するため、別projectに同名IDがあっても区別できます。
一覧の`header.project_id`をそのまま取得に使えます。ローカルrepoの無効化・移動後も中央vaultの
保存資料は参照可能です。参照はactive vault内に限定され、書き込みのrepo gateは維持されます。
旧list/getの`project_path`引数は`project_id`に置き換わりました。

```python
refinery_list_handoffs()  # 全projectのmetadata
refinery_list_handoffs(project_id="project-a")
refinery_get_handoff(project_id="project-a", handoff_id="search-fix-01")
```

createは既存IDを上書きしません。IDを省略すると生成しますが、応答不明時の照合のためSkillでは
保存前にIDを選びます。同じ作業にactive資料がある場合は`supersedes`でそのIDを指定し、
旧版の`header.updated_at`を`expected_updated_at`として渡します。`task_id`は旧版から継承します。
旧版指定なしの`expected_updated_at`、異なるtaskへの置き換え、archived資料の置き換えは拒否します。

archiveは本文を保持し、既にarchivedなら同じrevisionへの呼び出しは変更しません。
deleteはarchived資料だけを受け付け、`{deleted: true, project_id, handoff_id, path}`を返します。
古いrevision、未知のID、不正なschema、symlinkによる保存領域の転送は拒否します。
削除済みIDへの再実行は成功扱いにせず、存在確認して結果を判断します。

`refinery_validate`はhandoffのschema・配置・同じtaskのactive重複も検証します。
詳細と強制終了時の確認方法は[引き継ぎガイド](handoffs.md)を参照してください。

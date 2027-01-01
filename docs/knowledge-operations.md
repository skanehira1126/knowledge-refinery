# ナレッジ運用

この文書は、中央vaultに保存するexperienceとmemoryを継続的に保守するためのrunbookです。
昇華フロー、タグ階層、検索可能なfieldは[ナレッジモデルと検索](knowledge-model.md)、
データ形式の詳細は[YAML schema](schema.md)、Git操作の原則は[Git運用](git-operations.md)、
障害別の確認事項は[トラブルシューティング](troubleshooting.md)を参照してください。

## 運用の目的

- 将来の判断を変え得る試行をexperienceとして残す。
- 繰り返し使える原則だけをmemoryへ抽出する。
- 根拠、適用条件、限界を追跡できる状態を維持する。
- product Gitとvault Gitの履歴を混ぜない。
- 破損、競合、誤削除からGit履歴で復旧できる状態を保つ。

## 責任分界

| 操作 | 通常の担当 | 必要な確認 |
|---|---|---|
| project metadataの更新 | Codex / 作業者 | repoの安定した事実と現在revision |
| experienceの新規記録 | Codex / 作業者 | meaningfulな試行であること |
| project memoryの作成 | Codex / 作業者 | 原則2件以上の反復・相補的根拠と適用範囲。1件は利用者の明示依頼が必要 |
| shared memoryの新規作成・昇格 | Codexが候補を提示、利用者が承認 | 2 project以上の独立した根拠、scope、限界、反例、confidence |
| 既存のproject・shared memoryの改訂・統合・アーカイブ | エージェントが判断して反映 | 現在revision、反例、今も成立する条件、後継または取り下げの理由 |
| 既存ツリー配下のタグ登録 | 記録または修復を行うエージェント | 既存タグとの重複、親の登録、説明、現在revision |
| 最上位タグの追加 | 利用者が明示承認 | 名称、意味、vault全体への影響 |
| 指示対象の登録・方針更新 | エージェント | 作業で確認した変更と意図、現在の版。確認できた方針のみ更新 |
| 指示対象の廃止・履歴統合 | エージェントが根拠を確認 | vault Gitで原文を復元できない場合は対象と影響への明示承認 |
| experience・memory文書の削除 | 利用者が明示承認 | Git履歴と参照元の確認 |
| vaultのcommit・push・backup | vault管理者 | diff、機密情報、remote状態 |

自動処理やエージェントは、validationエラーの修復を理由に文書を黙って削除しません。
検索・診断・提案だけの依頼では書き込みません。修復を依頼された場合は、根拠を確認できた対象を
現在revisionで更新し、保存結果を読み戻します。承認が必要な操作は候補・差分を
先に具体化し、同じ対象と影響への既存承認があれば再確認しません。

## ナレッジのライフサイクル

### 1. Experienceを記録する

検証、比較、不採用判断、失敗、または再利用可能な発見を一つのexperienceへまとめます。
「この結果によって、将来のagentが何かを選ぶ、避ける、検証する、診断する方法が変わるか」を
record gateにします。答えがyesなら記録し、単なる完了報告、進捗log、明白なtypo修正、
新しい根拠・条件・反例を加えない反復は記録しません。

experienceには少なくとも次を含めます。

- 目的
- 試したこと
- 観察した事実と解釈
- 微妙だった点・限界
- 次の可能性
- 実際に確認したevidence

既存memoryが判断に影響した場合は、そのscope・project ID（project memoryの場合）・memory IDと当時の要点を添えます。改訂で意味が変わる場合は読んだ時点の`updated_at`も残します。「試したこと」には採用・見送りの理由と実際に選んだ行動を、「分かったこと」には観測した結果と根拠を書きます。たとえば「旧形式用の空欄補完を見送り、新形式の空欄を欠損として処理した。照合テストで未収集の3件を確認した」と記せます。事後レビューで初めて見つけた候補は事後の発見として扱い、結果を確認できなければ未確認と記します。

statusとconfidenceは[ナレッジモデルと検索](knowledge-model.md#status-confidence)の
決定表に従います。評価可能な否定結果は`completed`であり、失敗したという理由だけで
`inconclusive`や`abandoned`にはしません。

作成前に内容を表す安定したlowercase slugを`experience_id`として決めます。createのresponseを
受け取れず結果が不明な場合は、同じcallをすぐ再実行せず、そのIDをexact getし、必要ならID検索します。
存在しないことを確認した場合だけcreateをretryします。

既存experienceを更新するときは、直前に取得した `updated_at` を
`expected_updated_at` として渡します。stale revisionが拒否された場合は、最新内容を読み直し、
競合する変更を統合してから再実行します。
更新時のoptional fieldは省略すると現在値を保持します。evidenceと関係のlistは空listで消去できます。
experienceとmemoryには[登録済みの住所](knowledge-model.md#knowledge-tag)が1件必要です。
confidenceをclearするときは`clear_confidence: true`を明示します。

### 2. Project memoryへ抽出する

同じproject内で繰り返し利用できる判断原則をproject memoryへ抽出します。一度だけ観察した事実や、
適用条件が不明な知見はexperienceに留めます。原則として、同じ判断を反復して支持する、または
異なる条件から相補的に検証する2件以上のexperienceを根拠にします。

- 実在するsource experienceを最低1件指定する。
- 詳細な試行履歴はexperienceに残し、memoryには原則、条件、限界を書く。
- 既存memoryと意味が重なる場合は、新規作成よりrevision付き更新を優先する。
- 反例がある場合は削除せず、適用条件または未解決の競合として残す。

利用者が1件のexperienceからmemoryを作るよう明示依頼した場合だけ例外を認めます。その場合は
scopeを確認済み条件へ狭め、未反復であることと追加検証事項を本文へ書き、confidenceは`low`または
`medium`とし、`high`にはしません。

### 3. Shared memoryへ昇格する

shared memoryは、異なる2 project以上のexperienceが同じ原則を支持するときだけ候補にします。
sourceはすべて `project-id/experience-id` 形式で指定し、作成前に本文とevidenceを読みます。
schema条件を満たすだけでは作成しません。候補の原則、適用scope、限界、反例、confidence、
全source IDを利用者へ提示し、明示承認を得た後だけ新規作成または昇格します。

次の場合はsharedへ昇格しません。

- 根拠が1 projectに偏っている。
- 同じ実装や同じデータを複製しただけで、独立した検証ではない。
- project固有の前提を取り除くと原則が成立しない。
- 反例や適用限界を説明できない。

### 4. 更新・置換・削除を判断する {#memory-lifecycle}

- experienceは試行の履歴です。事実訂正や追記を除き、過去の結論を現在の結論へ書き換えません。
- 後続experienceが古いexperienceを置き換える場合は、後続側の `supersedes` と旧側の
  `status: superseded` を使って関係を残します。
- `related_experiences`と`supersedes`には同じprojectの実在IDだけを指定し、自己参照や
  両方への同一ID指定を行いません。
- 同じ判断が一部の条件で引き続き有効なら、同じmemory IDの適用条件を改訂し、根拠と限界を残します。反例の解釈が定まらない間は競合を本文に記します。
- 別のmemoryが元の適用範囲をすべて引き継いだ場合は、後継に有効な根拠・条件・例外を引き継いでから旧memoryをアーカイブします。旧側の`superseded_by`から後継をたどれます。前提そのものが失われた場合は、理由だけでアーカイブできます。
- 通常検索は`active`の原則を返します。過去の判断を調べるときは旧IDを直接取得するか、`include_archived: true`で検索します。アーカイブは元の本文・根拠・confidenceを保持します。
- 文書削除は通常の整理手段にしません。重複や誤記でも、参照元とGit履歴を確認し、利用者の
  明示承認を得てから実施します。

## 運用頻度

以下のコマンド例では、`REFINERY_VAULT` に実際のactive vaultの絶対パスを設定してから実行します。
active vaultは `knowledge-refinery doctor --target "$PROJECT_ROOT" --json` の
`project.active_vault` でも確認できます。

### 過去の知識が判断に役立つとき

自動運用では設計判断、原因調査、手法比較、既知の制約などに過去の知識が役立つ場合に検索します。
単純なtypo・書式変更では省略し、明示された検索依頼には応じます。同じ問いと根拠の結果を
再利用し、repo・active vault・enabled状態が変わらなければ直前のstatus確認も再利用できます。

```bash
PROJECT_ROOT="$(git rev-parse --show-toplevel)"
knowledge-refinery project status --target "$PROJECT_ROOT" --json
```

`ready: true`、`enabled: true`、`vault_match: true` のときだけrepo-scoped MCP toolsを使います。現在project memoryと
shared memory、現在project experienceの順に検索します。それでも判断できない場合は、
`refinery_list_projects`のmetadataから関連projectを選び、`project_ids`でbounded searchします。
対象を限定できない場合だけ`all_projects: true`へ広げます。`project_ids`と`all_projects: true`は
併用せず、併用はtool errorとして扱います。

### 意味のある試行の後

有効なrepoで固定hook等の運用指示が届いているとき、または明示的に記録を依頼されたときに実施します。検索・診断・提案のみの依頼では
書き込みません。価値がある記録は、定型的な確認質問を挟まず保存結果の確認まで進めます。

1. experienceとして残す価値があるか判断する。
2. 住所と補助タグを選び、`refinery_record_experience` で一つの統合記録を保存する。
3. 戻り値のIDを `refinery_get_experience` で読み直す。
4. vaultの差分を確認する。

今回と過去のexperienceが同じ判断原則を裏付けたら、その作業中にproject memoryを作成・更新します。
今後の特定の作業で毎回必要になる前提が判明したら、根拠を参照できる数行を該当するhook本文にも反映します。[memoryの運用](skills/refinery-memory.md)・[projectのhook本文](skills/refinery-curate-context.md)

### 定期監査または指定対象の修復

全体の棚卸しを依頼された場合は、以下の流れで監査します。指定したmetadataやtag説明の事実修正は、
対象と根拠だけを調べて修正・読み戻し・差分確認まで進め、全projectやmemoryを点検しません。
schema・provenanceの不備や具体的な整合性の懸念がある場合は`refinery_validate`を使います。
このtoolは常にactive vault全体を検査するため、対象外のエラーは別途報告し、修復範囲を広げません。
Git commit・pushは利用者が選んだvault運用の範囲で実施します。

1. `refinery-maintenance` Skillで `refinery_validate` を実行する。
2. project metadataが現在の名前、概要、検索用tag、主要技術を表しているか確認する。
3. [指示の履歴](skills/refinery-instructions.md)をproject別に検査する。中央vaultでは保存情報だけを扱う。利用repoでは外部編集、移動、消失、未登録、比較不能を区別する。
4. 修復も依頼されている場合、許可されたvalidationエラーをpath単位で修復して再validationする。
5. vault Gitのstatusとdiffを確認する。
6. Git操作も依頼された場合は、意図の明確な単位でcommitし、指定されたremoteへpushする。

```bash
git -C "$REFINERY_VAULT" status --short
git -C "$REFINERY_VAULT" diff --check
git -C "$REFINERY_VAULT" diff
```

### 指示の履歴を整理するとき

棚卸しで未要約の履歴が20件または2万字以上になった対象を見直します。Skillが判断理由と例外を維持できるものだけを統合し、直近5件、現行方針の根拠、重要な反例、共有・参照中の履歴を残します。ファイルの欠落から廃止を推測しません。廃止が確定すれば、理由と後継を残して専用の原文を整理します。

原文の自動削除には、vaultをルートとするGitのHEADで対象IDと内容が一致する必要があります。ステージ済みでも未コミットなら復元の根拠になりません。承認待ちのときは対象と復元不能な記録を示し、同じ版と範囲への承認後にのみ再実行します。既存vaultの `AGENTS.md` と `projects/<project_id>/AGENTS.md` に従来の一律承認条件が残る場合、内容を確認し、変更を依頼されるまでその条件を守ります。既存の個別指示を自動更新しません。

### 週次または蓄積量が増えたとき

- low confidenceまたは文脈不足のexperienceを確認する。
- 重複、矛盾、陳腐化したproject/shared memoryを検索する。
- project memoryからshared memoryへ昇格できる候補を探す。
- shared memoryのsourceが現在も存在し、2 project以上を維持しているか確認する。
- 長期間pushされていないcommitや未commit差分がないか確認する。

## Validationエラーの復旧

タグの旧形式や住所の未設定は[移行手順](schema.md#tag-migration)に沿って修復します。
検索は壊れた文書を隔離するため、検索が成功してもvault全体が正常とは限りません。定期的に
`refinery_validate` を実行し、返された `path` と `error` をすべて確認します。

復旧手順:

1. 対象文書と周辺のGit差分を確認する。
2. YAML、filename、ID、scope、source experienceのどれが不正か切り分ける。
3. Git履歴から直前の正常内容を確認する。
4. 最小限の修正を行い、`refinery_validate` を再実行する。
5. 対象の修復と必要な検証を終え、未解決エラーを報告する。Commitは利用者が選んだ運用の範囲で行う。

修復をまとめて適用してから再validationし、必要な確認が通った後は、新しい変更・失敗・具体的な
未解決リスクがある場合だけ追加検証します。未解決pathがある場合は理由とともに報告します。
対象外の既存エラーが残っていても、指定対象の修復・検証が済めばその依頼は完了できます。

```bash
git -C "$REFINERY_VAULT" diff -- "path/from/validation.md"
git -C "$REFINERY_VAULT" log --oneline -- "path/from/validation.md"
git -C "$REFINERY_VAULT" show COMMIT:"path/from/validation.md"
```

復旧前の差分を失わないよう、既知の正常commitへ戻す操作は内容を退避し、利用者が復旧方針を
確認した後に行います。evidenceの参照先が移動しただけの場合は、結論を削除せず制約として扱います。

## Revision競合の復旧

`expected_updated_at is stale` は、別の処理が同じ文書を先に更新したことを示します。

1. exact getで最新headerと本文を取得する。
2. 自分の変更と最新変更を比較する。
3. source、反例、条件を失わない形で統合する。
4. 最新の `updated_at` を指定して一度だけ再実行する。

最新revisionを読まずに同じ更新を繰り返したり、vaultファイルを直接上書きしたりしません。

## 機密情報の扱い

secret、credential、access token、PII（個人情報）、顧客dataをtitle、body、metadata、evidence、logへ
保存しません。logやcommand outputを根拠にするときは、機密値をredactしてから安全な抜粋または
参照だけを記録します。安全にredactできない場合は、内容を複製せず、非機密の説明と
「根拠をvaultへ保持できない」という限界だけを記録します。

validationや保守の報告でも、検出した値そのものを表示しません。影響するpathと種類だけを報告し、
修復には存在する`refinery-project`、`refinery-experience`、`refinery-memory`、
`refinery-maintenance` Skillと文書化されたcommandだけを使います。存在しないrepair skillや
commandを案内しません。

## Gitとbackup

CLIとMCPはcommit、push、backupを自動実行しません。vaultは独立Git repositoryとして管理し、
少なくとも次を満たす運用にします。

- 書き込みのまとまりごとにcommitする。
- activeに利用するvaultは日次を目安にprivate remoteへpushする。
- remoteとは別に、組織または個人の要件に沿った定期backupを持つ。
- backupからmarker、project領域、shared memory、Git履歴を復元できることを定期確認する。
- evidenceや本文へsecret、credential、不要な個人情報を保存しない。

product Gitとvault Gitのcommitやpull requestは常に分離します。

## 運用チェックリスト

### 書き込み前

- [ ] 対象repoが `ready: true` か。
- [ ] project metadataが現在のprojectを正確に表しているか。
- [ ] 既存memoryとexperienceを検索したか。
- [ ] evidenceを実際に確認したか。
- [ ] secret、credential、token、個人情報、顧客data、未redact logを含まないか。
- [ ] 更新の場合は最新revisionを取得したか。

### 書き込み後

- [ ] 保存した文書をexact getで読み直したか。
- [ ] 保守による書き込みのまとまり、または具体的な整合性の懸念がある場合、`refinery_validate` がvalidか。
- [ ] vault保守にproduct repoの変更を混ぜていないか。
- [ ] vault Gitのdiffに機密情報や意図しない変更がないか。
- [ ] 合意したGit運用に応じてcommit・pushし、保存のみの状態と区別して報告したか。

### 定期棚卸し

- [ ] dangling source、重複、矛盾、stale memoryを確認したか。
- [ ] shared memoryの根拠が2 project以上あるか。
- [ ] 未commit・未pushの変更が残っていないか。
- [ ] backupから復旧可能か。

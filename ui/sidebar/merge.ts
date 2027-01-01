import {
  View,
  button,
  check,
  context,
  el,
  errorMessage,
  note,
  row,
  select,
  small,
  stack,
  type Vault,
} from "./ui";
import type { Listing } from "./tags";

type Ref = {
  kind: string;
  project_id: string | null;
  id: string;
  before: string[];
  after?: string[];
  deduplicated?: boolean;
};
type Preview = {
  source_tag: string;
  target_tag: string;
  documents: Ref[];
  archived: Ref[];
  blockers: string[];
  affected_count: number;
  replacement_count: number;
  deduplication_count: number;
  target_count: number;
  result_count: number;
  confirmation_id: string | null;
};
type Receipt = {
  state: "applied" | "undone" | "interrupted" | "recovered";
  source_tag: string;
  target_tag: string;
  operation_id: string;
  affected_count: number;
  errors_before?: number;
  errors_after?: number;
};
function validation(receipt: Receipt) {
  return receipt.errors_before === undefined
    ? ""
    : ` 検証エラー ${receipt.errors_before} 件 → ${receipt.errors_after} 件。`;
}
function reference(ref: Ref) {
  const label =
    ref.kind === "experiences"
      ? "試行"
      : ref.project_id
        ? "プロジェクト原則"
        : "共有原則";
  return el(
    "div",
    "box stack tight",
    small(label + " · " + (ref.project_id ?? "共有") + " / " + ref.id),
    el("p", "", ref.before.join("、")),
    ref.after && el("strong", "", "→ " + ref.after.join("、")),
    ref.after && small(ref.deduplicated ? "重複解消" : "付け替え"),
  );
}

export async function previousMerge(view: View, vault: Vault) {
  const args = context({ project_path: null, vault_context: vault });
  const last = await view.request<Receipt | { state: "none" }>(
    "tag_merge_status",
    args,
  );
  if (last.state !== "interrupted" && last.state !== "applied") return null;
  const interrupted = last.state === "interrupted";
  const confirm = check();
  const panel = el(
    interrupted ? "div" : "details",
    "box stack",
    el(
      interrupted ? "h2" : "summary",
      "",
      interrupted ? "中断した処理があります" : "直近のタグ統合を元に戻す",
    ),
    el(
      "strong",
      "",
      last.source_tag +
        " → " +
        last.target_tag +
        " · " +
        last.affected_count +
        " 件",
    ),
    small("処理 ID　" + last.operation_id),
    note(
      interrupted
        ? "未完了の処理を取り消します。後から変更されたファイルがある場合は停止します。"
        : "辞書と参照先が統合直後の状態である場合に限り、元のタグと定義を復元します。",
    ),
    el(
      "label",
      "",
      confirm,
      interrupted ? "中断した処理の直前の状態に戻す" : "この統合を取り消す",
    ),
    button(interrupted ? "中断した処理を復旧" : "元に戻す", async () => {
      if (!confirm.checked) throw Error("復元する処理を確認してください。");
      await view.session.verify();
      const receipt = await view.request<Receipt>("undo_tag_merge", {
        ...args,
        operation_id: last.operation_id,
      });
      await view.session.verify();
      if (panel.isConnected)
        view.session.navigate({
          tab: "manage",
          tag: interrupted ? undefined : last.source_tag,
          notice:
            (interrupted
              ? "中断した処理を復旧しました。"
              : "統合前のタグと定義に戻しました。") + validation(receipt),
        });
    }),
  );
  return { panel, interrupted };
}

export function mergeEditor(view: View, vault: Vault, source: string) {
  const args = {
    ...context({ project_path: null, vault_context: vault }),
    all_projects: true,
  };
  const panel = stack();
  panel.append(
    button("別のタグに統合", async () => {
      const data = await view.request<Listing>("sidebar_tag_inventory", args);
      const options = data.tags.filter(
        (t) =>
          t.tag !== source &&
          !t.has_children &&
          t.defined &&
          t.tag.startsWith(source.split("/")[0] + "/"),
      );
      if (!options.length) {
        panel.replaceChildren(
          note("同じ分類内に統合できる登録済みの末端タグがありません。"),
        );
        return;
      }
      const output = stack();
      const destination = select(
        [
          ["", "統合先を選ぶ"],
          ...options.map((t): [string, string] => [
            t.tag,
            t.tag + " · " + t.description,
          ]),
        ],
        "",
        () => output.replaceChildren(),
      );
      const preview = button("統合の影響を確認", async () => {
        const target = destination.value;
        if (!target) throw Error("統合先を選んでください。");
        const operation = {
          project_path: null,
          vault_context: vault,
          source_tag: source,
          target_tag: target,
        };
        const diff = stack();
        output.replaceChildren(diff);
        await new View(diff, view.session).load(async (v) => {
          const plan = await v.request<Preview>("preview_tag_merge", operation);
          v.node.append(
            el("h3", "", source + " → " + target),
            el(
              "strong",
              "",
              `変更 ${plan.affected_count} 件 · 付け替え ${plan.replacement_count} 件 · 重複解消 ${plan.deduplication_count} 件`,
            ),
            small(
              `統合先の利用 ${plan.target_count} 件 → ${plan.result_count} 件（アーカイブを除く）`,
            ),
            ...plan.documents.map(reference),
            el(
              "h3",
              "",
              "アーカイブ · " + plan.archived.length + " 件（変更対象外）",
            ),
            ...plan.archived.map(reference),
          );
          if (!plan.confirmation_id || plan.blockers.length) {
            v.node.append(
              ...plan.blockers.map((reason) => el("p", "warn", reason)),
            );
            return;
          }
          const approval = check();
          const actions = stack();
          actions.append(
            el(
              "label",
              "",
              approval,
              "全プロジェクトの上記の変更と、辞書からの " +
                source +
                " の削除を確認しました。",
            ),
            button(
              "統合を適用",
              async () => {
                if (!approval.checked)
                  throw Error("変更対象を確認してください。");
                destination.disabled = preview.disabled = true;
                try {
                  await v.session.verify();
                  const receipt = await v.request<Receipt>("apply_tag_merge", {
                    ...operation,
                    confirmation_id: plan.confirmation_id,
                  });
                  await v.session.verify();
                  if (v.node.isConnected)
                    v.session.navigate({
                      tab: "manage",
                      tag: target,
                      notice:
                        source + " を統合しました。" + validation(receipt),
                    });
                } catch (error) {
                  actions.replaceChildren(
                    errorMessage(error),
                    note("最新の処理状態と差分を確認してください。"),
                    button("再読み込み", () =>
                      v.session.navigate({ tab: "manage", tag: source }),
                    ),
                  );
                }
              },
              "primary",
            ),
          );
          v.node.append(actions);
        });
      });
      panel.replaceChildren(
        el("h3", "", "末端タグを統合"),
        note(
          "全プロジェクトと共有原則を調べます。適用すると元のタグ定義を削除します。次の統合を行うと前の統合は戻せなくなります。",
        ),
        el("label", "", "統合先", destination),
        row(preview),
        output,
      );
    }),
  );
  return panel;
}

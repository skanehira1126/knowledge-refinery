import { draft } from "./bridge";
import {
  badge,
  button,
  check,
  date,
  el,
  note,
  pages,
  row,
  select,
  small,
  stack,
  type View,
} from "./ui";

type Header = {
  project_id: string;
  handoff_id: string;
  title: string;
  goal: string;
  done_when: string;
  status: string;
  updated_at: string;
  created_at: string;
  supersedes?: string;
  superseded_by?: string;
};
type Snapshot = { header: Header; body: string };

export async function handoffs(view: View, project = "", archived = false) {
  const { list, detail } = view.split();
  const snapshots = await view.request<Pick<Snapshot, "header">[]>(
    "list_handoffs",
    { include_archived: archived },
  );
  const records = snapshots
    .map((s) => s.header)
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
  const projects = [...new Set(records.map((h) => h.project_id))].sort();
  if (!projects.includes(project)) project = "";
  const visible = records.filter((h) => !project || h.project_id === project);
  const history = check();
  history.checked = archived;
  const refresh = (id: string) => {
    void view.load((v) => handoffs(v, id, history.checked));
  };
  history.onchange = () => refresh(project);
  const projectOptions = projects.map((id): [string, string] => [id, id]);
  list.append(
    el(
      "label",
      "",
      "プロジェクト",
      select([["", "すべて"], ...projectOptions], project, refresh),
    ),
    el("label", "", history, "アーカイブを含める"),
    small(`${visible.length} 件 · 新しい順`),
    pages(visible, (h) => {
      const item = button(
        stack(
          small(h.project_id + " · " + date(h.created_at)),
          el("strong", "", h.title),
          h.status === "archived" && badge("アーカイブ済み"),
        ),
        () => {
          list.querySelector("[aria-current]")?.removeAttribute("aria-current");
          item.setAttribute("aria-current", "true");
          return open(h.project_id, h.handoff_id);
        },
        "item",
      );
      return item;
    }),
  );
  detail.node.append(
    note("再開したい引き継ぎを選んでください。保存した資料は変更されません。"),
  );
  function open(project_id: string, handoff_id: string): Promise<void> {
    return detail.load(async (v) => {
      const args = { project_id, handoff_id };
      const snapshot = await v.request<Snapshot>("get_handoff", args);
      const h = snapshot.header;
      const request = stack();
      v.node.append(
        row(
          badge(h.status === "active" ? "有効" : "アーカイブ済み"),
          small(project_id + " / " + handoff_id),
        ),
        el("h1", "", h.title),
        small(date(h.updated_at) + " 更新"),
        el(
          "div",
          "box stack",
          el("h3", "", "目的"),
          el("pre", "", h.goal),
          el("h3", "", "完了条件"),
          el("pre", "", h.done_when),
        ),
        el("pre", "", snapshot.body),
        row(
          h.supersedes &&
            button("前版を確認", () => open(project_id, h.supersedes!), "link"),
          h.superseded_by &&
            button(
              "後続の資料を確認",
              () => open(project_id, h.superseded_by!),
              "link",
            ),
        ),
        request,
      );
      if (h.status !== "active") return;
      request.append(
        button(
          "再開依頼を下書き",
          async () => {
            await v.session.verify();
            const current = await v.request<Snapshot>("get_handoff", args);
            await v.session.verify();
            if (!request.isConnected) return;
            if (
              current.header.status !== "active" ||
              current.header.updated_at !== h.updated_at ||
              current.header.goal !== h.goal ||
              current.header.title !== h.title ||
              current.header.done_when !== h.done_when ||
              current.body !== snapshot.body
            ) {
              request.replaceChildren(
                note("資料が変更されました。最新の状態を確認してください。"),
                button("資料を確認", () =>
                  open(project_id, current.header.superseded_by ?? handoff_id),
                ),
              );
              return;
            }
            const text = `$refinery-handoff で project_id=${project_id}、handoff_id=${handoff_id} の引き継ぎを読み、作業先と現在のファイルや実行結果を照合してから再開してください。`;
            if (await draft(text).catch(() => false)) {
              request.replaceChildren(
                note(
                  "新しいチャットに下書きを開きました。作業先を確認して送信してください。",
                ),
              );
            } else {
              const field = el("textarea");
              field.value = text;
              field.readOnly = true;
              field.ariaLabel = "再開依頼の下書き";
              const status = small(
                "新しいチャットに貼り付け、作業先を確認してください。",
              );
              request.replaceChildren(
                field,
                button("下書きをコピー", async () => {
                  field.select();
                  try {
                    await navigator.clipboard.writeText(text);
                    status.textContent = "コピーしました。";
                  } catch {
                    status.textContent =
                      "選択した下書きを手動でコピーしてください。";
                  }
                }),
                status,
              );
            }
          },
          "primary",
        ),
        small("新しいチャットで内容と作業先を確認してから送信できます。"),
      );
    }, true);
  }
}

import { mergeEditor, previousMerge } from "./merge";
import {
  View,
  badge,
  button,
  check,
  context,
  el,
  form,
  input,
  note,
  pages,
  row,
  search,
  select,
  small,
  stack,
  type Route,
  type Scope,
} from "./ui";

export type Tag = {
  tag: string;
  description: string | null;
  defined: boolean;
  has_children: boolean;
  document_count: number;
  direct_count: number;
  experience_count: number;
  project_memory_count: number;
  shared_memory_count: number;
};
export type Listing = {
  tags: Tag[];
  parent?: Tag | null;
  taxonomy_updated_at: string | null;
  unaddressed_count: number;
  skipped_count: number;
};
const parentOf = (path: string) =>
  path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : undefined;
const slug = /^[a-z0-9][a-z0-9-]*$/;
const stats = (t: Tag) =>
  el(
    "div",
    "box stack tight",
    el(
      "strong",
      "",
      `配下を含む ${t.document_count} 件 · 直接 ${t.direct_count} 件`,
    ),
    small(
      `試行 ${t.experience_count} · プロジェクト原則 ${t.project_memory_count} · 共有原則 ${t.shared_memory_count}`,
    ),
  );
function variants(tags: Tag[]) {
  const groups = new Map<string, Tag[]>();
  for (const tag of tags) {
    const parts = tag.tag.split("/");
    if (parts.length === 1) continue;
    const key = parts[0] + "/" + parts.at(-1)!.replaceAll("-", "");
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(tag);
  }
  const matches = new Set<Tag>();
  for (const [key, group] of groups) {
    const segment = key.split("/")[1];
    if (new Set(group.map((t) => t.tag.split("/").at(-1))).size > 1)
      group.forEach((tag) => matches.add(tag));
    for (let size = 1; size <= 3; size++) {
      if (segment.length - size < 5 && !(size === 1 && segment.endsWith("s")))
        continue;
      const shorter = groups.get(key.slice(0, -size));
      if (shorter) [...shorter, ...group].forEach((tag) => matches.add(tag));
    }
  }
  return [...matches];
}

export async function tags(view: View, scope: Scope, route: Route) {
  const { list, detail } = view.split();
  const { tab, tag, query, filter } = route;
  const all = !!scope.vault_context || !!route.all;
  const edit = tab === "manage";
  const args = { ...context(scope), all_projects: all };
  const go = (next: Partial<Route>) =>
    view.session.navigate({ tab, all, ...next });
  const choose = (tag?: string) => go({ tag });
  if (edit && scope.vault_context) {
    const previous = await previousMerge(view, scope.vault_context);
    if (previous) {
      if (previous.interrupted) {
        view.node.replaceChildren(previous.panel);
        return;
      }
      detail.node.append(previous.panel);
    }
  }
  const data = filter
    ? await view.request<Listing>("sidebar_tag_inventory", args)
    : query
      ? await view.request<Listing>("search_knowledge_tags", {
          ...args,
          terms: query.split(/\s+/),
        })
      : await view.request<Listing>("browse_knowledge_tags", {
          ...args,
          parent_tag: tag ?? null,
        });
  const { parent, tags: items } = data;
  const visible =
    filter === "variants"
      ? variants(items)
      : filter === "unknown"
        ? items.filter((t) => !t.defined)
        : filter === "zero"
          ? items.filter((t) => t.defined && !t.document_count)
          : items;
  if (!scope.vault_context) {
    const field = check();
    field.checked = all;
    field.onchange = () =>
      go({ ...route, notice: undefined, all: field.checked });
    list.append(el("label", "", field, "全プロジェクトを集計"));
  }
  list.append(
    small(
      (all ? "全プロジェクト" : "このプロジェクト") +
        " ＋ 共有原則 · アーカイブを除く",
    ),
    search(query ?? "", "パス・説明で検索", (query) => go({ query })),
  );
  if (edit) {
    list.append(
      el(
        "label",
        "",
        "棚卸し",
        select(
          [
            ["", "階層で選ぶ"],
            ["unknown", "辞書に未登録"],
            ["zero", "この範囲で利用 0 件"],
            ["variants", "表記ゆれ候補"],
          ],
          filter ?? "",
          (filter) => go({ filter }),
        ),
      ),
    );
    if (filter === "variants")
      list.append(
        small("同じ分類内でハイフンや語尾の数文字が異なる名前を並べています。"),
      );
  }
  if (data.unaddressed_count || data.skipped_count)
    list.append(
      el(
        "p",
        "warn",
        `範囲全体で住所未確定 ${data.unaddressed_count} 件、読み取り失敗 ${data.skipped_count} 件。件数は読み取れた記録のみです。`,
      ),
    );
  if (tag || query || filter)
    list.append(button("← 最上位へ", () => choose(), "link"));
  if (tag && parentOf(tag))
    list.append(
      button("↑ " + parentOf(tag), () => choose(parentOf(tag)), "link"),
    );
  list.append(
    el(
      "h3",
      "",
      query || filter
        ? "候補 " + visible.length + " 件"
        : tag
          ? "子タグ"
          : "分類",
    ),
  );
  if (visible.length)
    list.append(
      pages(visible, (t) =>
        button(
          el(
            "div",
            "stack tight",
            el("strong", "", t.tag),
            small(t.description ?? "未登録"),
            row(
              badge(`${t.document_count} 件`),
              small(
                `直接 ${t.direct_count}${t.has_children ? " · 子タグあり" : ""}`,
              ),
            ),
          ),
          () => choose(t.tag),
          "item",
        ),
      ),
    );
  else
    list.append(
      small(tag ? "子タグはありません。" : "該当するタグはありません。"),
    );
  if (route.notice) detail.node.append(el("p", "notice", route.notice));
  if (!tag || !parent) {
    detail.node.append(
      el("h1", "", edit ? "タグ辞書の管理" : "タグから探す"),
      note(
        tag
          ? "指定されたタグは現在の範囲にありません。"
          : edit
            ? "タグを選ぶと説明を編集できます。変更は全プロジェクト共通の辞書に保存されます。"
            : "分類や検索結果からタグを選ぶと、説明と利用件数を確認できます。",
      ),
    );
    if (edit)
      detail.node.append(
        el(
          "details",
          "box",
          el("summary", "", "最上位タグを追加"),
          editor(view, scope, all, data, "root"),
        ),
      );
    return;
  }
  detail.node.append(
    row(
      badge(parent.defined ? "登録済み" : "未登録"),
      small(parent.has_children ? "子タグあり" : "末端"),
    ),
    el("h1", "", tag),
    el(
      "pre",
      "",
      parent.description ??
        "この範囲の記録にあり、辞書には登録されていません。",
    ),
    stats(parent),
    row(
      button("原則と試行を見る", () => go({ tab: "memory", tag })),
      button(
        edit ? "タグから探す" : "このタグを管理",
        () => go({ tab: edit ? "tags" : "manage", tag }),
        "link",
      ),
    ),
  );
  if (!edit) return;
  if (!parent.defined && parentOf(tag)) {
    const ancestors = await view.request<Listing>(
      "sidebar_tag_inventory",
      args,
    );
    const missing = tag
      .split("/")
      .slice(0, -1)
      .map((_, i) =>
        tag
          .split("/")
          .slice(0, i + 1)
          .join("/"),
      )
      .find((p) => !ancestors.tags.some((t) => t.tag === p && t.defined));
    if (missing) {
      detail.node.append(
        note("先に不足している親を登録してください。"),
        button("親を登録 · " + missing, () => choose(missing)),
      );
      return;
    }
  }
  detail.node.append(
    el("h3", "", parent.defined ? "説明を編集" : "このパスを登録"),
    editor(view, scope, all, data, "current"),
  );
  if (parent.defined && !parent.has_children && tag.includes("/")) {
    if (scope.vault_context)
      detail.node.append(mergeEditor(view, scope.vault_context, tag));
    else
      detail.node.append(
        small(
          "タグを統合するには「参照元を変更」から中央 vault を指定してください。",
        ),
      );
  }
  if (parent.defined && tag.split("/").length < 3)
    detail.node.append(
      el(
        "details",
        "box",
        el("summary", "", "子タグを追加"),
        editor(view, scope, all, data, "child"),
      ),
    );
}

function editor(
  view: View,
  scope: Scope,
  all: boolean,
  data: Listing,
  mode: "current" | "child" | "root",
) {
  const current = data.parent;
  const segment = input("", "英小文字・数字・ハイフン");
  segment.required = true;
  const desc = el("textarea");
  desc.required = true;
  desc.value = mode === "current" ? (current?.description ?? "") : "";
  const root =
    mode === "root" ||
    (mode === "current" && !current?.defined && !parentOf(current!.tag));
  const approved = check();
  const feedback = stack();
  const path = () =>
    mode === "current"
      ? current!.tag
      : mode === "child"
        ? current!.tag + "/" + segment.value.trim()
        : segment.value.trim();
  const target = el("strong");
  function changed() {
    target.textContent = path() || "新しい最上位タグ";
    approved.checked = false;
  }
  segment.oninput = changed;
  desc.oninput = changed;
  changed();
  let revision = data.taxonomy_updated_at;
  return form(
    mode === "current" && current?.defined ? "説明を保存" : "タグを登録",
    async () => {
      const tag = path(),
        description = desc.value.trim();
      if (
        tag.split("/").length > 3 ||
        !tag.split("/").every((part) => slug.test(part)) ||
        (mode !== "current" && !slug.test(segment.value.trim()))
      )
        throw Error(
          "1階層分を英小文字・数字・ハイフンで入力してください。先頭は英数字です。",
        );
      if (!description) throw Error("説明を入力してください。");
      if (root && !approved.checked)
        throw Error("最上位タグを追加するには承認が必要です。");
      if (
        mode !== "current" &&
        data.tags.some((t) => t.tag === tag && t.defined)
      )
        throw Error("その名前はすでに登録されています。");
      const args = context(scope);
      const read = () =>
        view.request<Listing>("browse_knowledge_tags", {
          ...args,
          all_projects: all,
          parent_tag: tag,
        });
      await view.session.verify();
      const before = await read();
      if ((mode !== "current" || !current?.defined) && before.parent?.defined)
        throw Error("このタグは登録済みです。最新の説明を確認してください。");
      let saved: { taxonomy_updated_at: string };
      try {
        if (before.taxonomy_updated_at !== revision)
          throw Error("辞書が変更されました。");
        saved = await view.request("update_tag_description", {
          ...args,
          tag,
          description,
          expected_updated_at: revision,
          ...(root ? { approve_new_root: true } : {}),
        });
      } catch (error) {
        const latest = await read();
        if (latest.taxonomy_updated_at !== revision) {
          feedback.replaceChildren(
            el("p", "warn", "辞書が変更されました。入力は保存されていません。"),
            el(
              "pre",
              "box",
              "最新の説明\n" + (latest.parent?.description ?? "未登録"),
            ),
            el("pre", "box", "入力した説明\n" + description),
          );
          if (mode === "current" && current?.defined && latest.parent?.defined)
            feedback.append(
              button("最新の版を確認して編集を続ける", () => {
                revision = latest.taxonomy_updated_at;
                feedback.replaceChildren(
                  note("再度「説明を保存」を押すと、確認した版に保存します。"),
                );
              }),
            );
          return;
        }
        throw error;
      }
      const result = await read();
      await view.session.verify();
      if (
        result.taxonomy_updated_at !== saved.taxonomy_updated_at ||
        result.parent?.description !== description
      )
        throw Error(
          "保存後の版を確認できません。最新の説明を再読み込みしてください。",
        );
      if (view.node.isConnected)
        view.session.navigate({
          tab: "manage",
          tag,
          all,
          notice: "辞書に保存し、最新の説明を確認しました。",
        });
    },
    mode !== "current" &&
      el("label", "", mode === "child" ? "子タグ名" : "最上位タグ名", segment),
    target,
    el("label", "", "説明", desc),
    small(
      "全プロジェクト共通のタグ辞書を変更します。記録の本文やタグは変わりません。",
    ),
    root &&
      el(
        "label",
        "",
        approved,
        "この名前と意味で全プロジェクトに最上位タグを追加することを承認します。",
      ),
    feedback,
  );
}

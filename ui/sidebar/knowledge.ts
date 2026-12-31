import {
  View,
  badge,
  button,
  context,
  date,
  el,
  note,
  pages,
  row,
  search,
  select,
  small,
  stack,
  type Project,
  type Route,
  type Scope,
} from "./ui";

type Reference = {
  kind: "experience" | "memory";
  id: string;
  project_id: string | null;
};
type Entry = Reference & {
  title: string;
  summary: string;
  updated_at: string;
  confidence: string | null;
  status: string;
  tags: string[];
};
type Document = {
  body: string;
  header: Omit<Entry, "kind" | "id"> & {
    purpose?: string;
    source_experiences?: string[];
    evidence?: Record<string, string>[];
  };
};
const kind = (e: Reference) =>
  e.kind === "experience"
    ? "試行"
    : e.project_id
      ? "プロジェクト原則"
      : "共有原則";
const labels: Record<string, string> = {
  active: "有効",
  archived: "アーカイブ済み",
  completed: "完了",
  inconclusive: "結論保留",
  abandoned: "中止",
  superseded: "後続あり",
  high: "高",
  medium: "中",
  low: "低",
  type: "種類",
  path: "パス",
  git_state: "Git 状態",
  retention: "保持方法",
  url: "URL",
  commit: "コミット",
  description: "説明",
};
const localized = (key: string) => labels[key] ?? key;
const terms = (query: string | undefined) =>
  query?.trim() ? query.trim().split(/\s+/) : [];

export async function knowledge(view: View, scope: Scope, route: Route) {
  const { list, detail } = view.split();
  const all = !!scope.vault_context || !!route.all;
  const filters = {
    ...context(scope),
    terms: terms(route.query),
    tags: route.tag ? [route.tag] : [],
    all_projects: all,
  };
  const records = await Promise.all(
    ["search_memory", "search_experiences"].map((name) =>
      view.request<Entry[]>(name, filters),
    ),
  );
  const entries = records
    .flat()
    .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
  const { navigate } = view.session;
  const type = route.filter ?? "";
  const visible = entries.filter((e) => !type || kind(e) === type);
  const metadata = stack();
  if (!scope.vault_context) {
    const project = await view.request<Project>(
      "get_project_metadata",
      context(scope),
    );
    metadata.append(projectInfo(project));
  } else {
    const projects = await view.request<Project[]>("list_projects", {
      vault_context: scope.vault_context,
    });
    metadata.append(
      el(
        "details",
        "",
        el("summary", "", "プロジェクト情報"),
        ...projects.map(projectInfo),
      ),
    );
  }
  list.append(
    metadata,
    search(route.query ?? "", "タイトルや本文を検索", (query) =>
      navigate({ ...route, query }),
    ),
    el(
      "label",
      "",
      "種類",
      select(
        [
          ["", "すべて"],
          ...["プロジェクト原則", "共有原則", "試行"].map(
            (name): [string, string] => [name, name],
          ),
        ],
        type,
        (filter) => navigate({ ...route, filter }),
      ),
    ),
    small(
      `${all ? "全プロジェクト" : "このプロジェクト"} ＋ 共有 · ${visible.length} 件`,
    ),
  );
  if (route.tag)
    list.append(
      row(
        button(
          route.tag,
          () => navigate({ tab: "tags", tag: route.tag, all }),
          "chip",
        ),
        button(
          "絞り込み解除",
          () => navigate({ ...route, tag: undefined }),
          "link",
        ),
      ),
    );
  list.append(
    pages(visible, (e) => {
      const node = button(
        el(
          "div",
          "stack tight",
          small(e.project_id ? kind(e) + " · " + e.project_id : kind(e)),
          el("strong", "", e.title),
          small(e.summary),
          small(date(e.updated_at)),
        ),
        () => {
          list.querySelector("[aria-current]")?.removeAttribute("aria-current");
          node.setAttribute("aria-current", "true");
          return show(e);
        },
        "item",
      );
      return node;
    }),
  );
  detail.node.append(
    note(
      "原則を選ぶと出典の試行を、試行を選ぶと証拠や参照元の原則を確認できます。",
    ),
  );
  function show(ref: Reference): Promise<void> {
    return detail.load(async (v) => {
      const args = context(scope);
      const memory = ref.kind === "memory";
      const source = ref.project_id + "/" + ref.id;
      const doc = memory
        ? await v.request<Document>("get_memory", {
            ...args,
            memory_id: ref.id,
            scope: ref.project_id ? "project" : "shared",
            project_id: ref.project_id,
          })
        : await v.request<Document>("get_experience", { ...args, source });
      const h = doc.header;
      v.node.append(
        row(
          badge(kind(ref)),
          small((ref.project_id ?? "共有") + " / " + ref.id),
        ),
        el("h1", "", h.title),
        small(
          [
            localized(h.status ?? "active"),
            "確信度 " + localized(h.confidence ?? "未設定"),
            date(h.updated_at) + " 更新",
          ].join(" · "),
        ),
        el(
          "div",
          "box stack",
          el("h3", "", memory ? "要約" : "目的"),
          el("pre", "", h.summary ?? h.purpose),
        ),
        row(
          ...h.tags.map((tag) =>
            button(tag, () => navigate({ tab: "tags", tag, all }), "chip"),
          ),
        ),
        el("pre", "", doc.body),
      );
      if (memory) {
        v.node.append(el("h3", "", "出典の試行"));
        for (const item of h.source_experiences ?? []) {
          const [owner, id] = item.includes("/")
            ? item.split("/")
            : [ref.project_id, item];
          v.node.append(
            button(
              owner + "/" + id,
              () => show({ kind: "experience", project_id: owner, id: id! }),
              "link",
            ),
          );
        }
      } else {
        v.node.append(el("h3", "", "証拠"));
        if (!h.evidence?.length)
          v.node.append(small("証拠の登録はありません。"));
        for (const evidence of h.evidence ?? []) {
          v.node.append(
            el(
              "div",
              "box stack tight",
              ...Object.entries(evidence).map(([k, value]) =>
                row(small(localized(k)), String(value)),
              ),
            ),
          );
        }
        v.node.append(el("h3", "", "この試行を参照する原則"));
        // Local sources can be bare or qualified. A bare ID is meaningful only
        // in its owning project, never across projects sharing the same ID.
        const backrefs = await Promise.all(
          [source, ref.id].map((id) =>
            v.request<Entry[]>("search_memory", {
              ...args,
              project_ids: [ref.project_id],
              source_experiences: [id],
              ...(id === ref.id ? { scopes: ["project"] } : {}),
            }),
          ),
        );
        const unique = new Map(
          backrefs.flat().map((e) => [JSON.stringify([e.project_id, e.id]), e]),
        );
        v.node.append(
          pages([...unique.values()], (e) =>
            button(kind(e) + " · " + e.title, () => show(e), "item"),
          ),
        );
      }
    }, true);
  }
}

function projectInfo(p: Project) {
  return el(
    "details",
    "box",
    el("summary", "", "プロジェクト情報 · " + p.name),
    el("p", "", p.summary || "概要未設定"),
    small("検索用タグ　" + (p.tags.join("、") || "なし")),
    small("使用技術　" + (p.technologies.join("、") || "なし")),
    small(date(p.updated_at) + " 更新"),
  );
}

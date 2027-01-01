import { call, connect } from "./bridge";
import { knowledge } from "./knowledge";
import { tags } from "./tags";
import { handoffs } from "./handoffs";
import {
  View,
  button,
  el,
  errorMessage,
  form,
  input,
  note,
  row,
  small,
  stack,
  type Session,
  type Route,
  type Tab,
  type Vault,
} from "./ui";

const main = document.querySelector("main")!;
const nav = document.querySelector("nav")!;
const version = document.querySelector("#version")!;
const tabs: [Tab, string, string][] = [
  ["handoff", "引き継ぎ", "M3 12a9 9 0 1 0 3-6L3 9M3 3v6h6m3-2v5l3 2"],
  [
    "memory",
    "原則と根拠",
    "M6 8v8m0-8a3 3 0 1 0 0-6 3 3 0 0 0 0 6m0 8a3 3 0 1 0 0 6 3 3 0 0 0 0-6m12-8a3 3 0 1 0 0-6 3 3 0 0 0 0 6m0 0v1c0 6-12 1-12 7",
  ],
  ["tags", "タグから探す", "M3 3h9l9 9-9 9-9-9z M8 8h.1"],
  ["manage", "タグ管理", "M3 6h6m5 0h7M3 18h10m5 0h3M9 3h5v6H9zM13 15h5v6h-5z"],
];
const info = () =>
  call<{ active_vault_id: string | null; version: string }>("info");
type Status = {
  ready: boolean;
  enabled: boolean;
  vault_match: boolean;
  active_vault_id: string;
  project_id: string;
};
const projectStatus = (project_path: string) =>
  call<Status>("sidebar_project_status", { project_path });
async function start() {
  const initial = await info();
  version.textContent = "v" + initial.version;
  if (!initial.active_vault_id)
    throw Error(
      "接続先の vault を確認できません。CLI で vault の設定を確認してください。",
    );
  let activeTab: Tab = "handoff";
  const session: Session = {
    navigate,
    verify: async () => {
      if ((await info()).active_vault_id !== initial.active_vault_id) {
        if (session === current)
          disconnected(
            Error("接続先の vault が変わりました。再接続してください。"),
          );
        throw Error("接続先が変わりました。");
      }
      const scope = session.scope;
      const checking = activeTab;
      if (checking !== "handoff" && scope?.project_path) {
        const status = await projectStatus(scope.project_path);
        if (session.scope !== scope || activeTab !== checking) return;
        if (
          !status.ready ||
          !status.enabled ||
          !status.vault_match ||
          status.project_id !== scope.project_id ||
          status.active_vault_id !== initial.active_vault_id
        ) {
          session.scope = undefined;
          navigate({ tab: activeTab });
          throw Error("参照元の連携状態が変わりました。");
        }
      }
    },
  };
  current = session;
  function navigate(route: Route) {
    if (current !== session) return;
    const { tab } = route;
    activeTab = tab;
    nav.replaceChildren(
      ...tabs.map(([key, label, path]) => {
        const item = button(label, () => navigate({ tab: key }));
        const svg = document.createElementNS(
          "http://www.w3.org/2000/svg",
          "svg",
        );
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("aria-hidden", "true");
        const icon = document.createElementNS(svg.namespaceURI, "path");
        icon.setAttribute("d", path);
        svg.append(icon);
        item.prepend(svg);
        item.ariaPressed = String(tab === key);
        return item;
      }),
    );
    main.replaceChildren();
    const content = stack();
    if (tab !== "handoff") {
      const scope = session.scope;
      if (!scope) {
        chooseScope(route);
        return;
      }
      main.append(
        row(
          small(
            scope.vault_context
              ? "中央 vault · " + scope.vault_context.vault_id
              : "プロジェクト · " + scope.project_id,
          ),
          button(
            "参照元を変更",
            () => {
              session.scope = undefined;
              navigate({ tab });
            },
            "link push",
          ),
        ),
      );
    }
    main.append(content);
    const view = new View(content, session);
    if (tab === "handoff") void view.load((v) => handoffs(v));
    else {
      const scope = session.scope!;
      void view.load((v) =>
        tab === "memory" ? knowledge(v, scope, route) : tags(v, scope, route),
      );
    }
  }
  function chooseScope(route: Route) {
    const project = input("", "リポジトリの絶対パス");
    project.required = true;
    const panel = el(
      "div",
      "box stack",
      el("h2", "", "参照元を選ぶ"),
      note(
        "連携済みのリポジトリを指定すると、そのプロジェクトと共有の原則を参照できます。",
      ),
    );
    panel.append(
      form(
        "リポジトリを確認",
        async () => {
          const path = project.value.trim();
          const status = await projectStatus(path);
          if (!panel.isConnected) return;
          if (
            !status.ready ||
            !status.enabled ||
            !status.vault_match ||
            status.active_vault_id !== initial.active_vault_id
          )
            throw Error(
              "連携状態と vault の一致を確認できません。リポジトリの設定を確認してください。",
            );
          session.scope = { project_path: path, project_id: status.project_id };
          navigate(route);
        },
        el("label", "", "参照元リポジトリ", project),
      ),
    );
    if (route.tab === "manage") {
      const vault = input("", "中央 vault の絶対パス");
      vault.required = true;
      panel.append(
        el(
          "details",
          "",
          el("summary", "", "中央 vault を指定してタグを保守する"),
          form(
            "中央 vault を照合",
            async () => {
              const { vault_context } = await call<{ vault_context: Vault }>(
                "vault_status",
                { vault_path: vault.value.trim() },
              );
              if (!panel.isConnected) return;
              if (vault_context.vault_id !== initial.active_vault_id)
                throw Error("接続先が変わりました。再接続してください。");
              session.scope = { project_path: null, vault_context };
              navigate(route);
            },
            note(
              "全プロジェクトと共有原則のタグを集計します。タグの統合にはこちらを使います。",
            ),
            el("label", "", "保守する vault", vault),
          ),
        ),
      );
    }
    main.append(panel);
  }
  navigate({ tab: "handoff" });
}
let current: Session | undefined;
function disconnected(error: unknown) {
  current = undefined;
  nav.replaceChildren();
  version.textContent = "未接続";
  main.replaceChildren(
    errorMessage(error),
    button("再接続", () => start().catch(disconnected)),
  );
}
connect().then(start).catch(disconnected);

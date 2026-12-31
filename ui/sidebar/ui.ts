import { call } from "./bridge";

export type Child = Node | string | null | false | undefined;
export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  cls = "",
  ...children: Child[]
) {
  const node = document.createElement(tag);
  node.className = cls;
  for (const child of children) if (child) node.append(child);
  return node;
}
export const stack = (...children: Child[]) => el("div", "stack", ...children);
export const row = (...children: Child[]) => el("div", "row", ...children);
export const small = (text: string) => el("small", "", text);
export const note = (text: string) => el("p", "note", text);
export const badge = (text: string) => el("span", "badge", text);
export const date = (value: string) =>
  new Date(value).toLocaleString("ja-JP", {
    dateStyle: "medium",
    timeStyle: "short",
  });
export function errorMessage(error: unknown) {
  const msg = el(
    "p",
    "",
    error instanceof Error
      ? error.message
      : "接続を確認して再試行してください。",
  );
  msg.role = "alert";
  return msg;
}
type Action = () => void | Promise<void>;
export function button(content: Child, action: Action, cls = "") {
  const node = el("button", cls, content);
  node.type = "button";
  node.onclick = async () => {
    node.disabled = true;
    try {
      await action();
    } catch (error) {
      node.after(errorMessage(error));
    } finally {
      node.disabled = false;
    }
  };
  return node;
}
export function input(value = "", placeholder = "") {
  const field = el("input");
  field.value = value;
  field.placeholder = placeholder;
  return field;
}
export function check() {
  const field = input();
  field.type = "checkbox";
  return field;
}
export function form(label: string, action: Action, ...children: Child[]) {
  const submit = el("button", "primary", label);
  const error = el("div");
  const node = el("form", "", ...children, submit, error);
  node.onsubmit = async (e) => {
    e.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    error.replaceChildren();
    try {
      await action();
    } catch (e) {
      error.append(errorMessage(e));
    } finally {
      submit.disabled = false;
    }
  };
  return node;
}
export function search(
  value: string,
  placeholder: string,
  run: (value: string) => void,
) {
  const field = input(value, placeholder);
  field.type = "search";
  field.ariaLabel = placeholder;
  const box = form("検索", () => run(field.value.trim()), field);
  box.lastElementChild!.classList.add("search-error");
  box.className = "search";
  return box;
}
export function select(
  values: [string, string][],
  value: string,
  run: (next: string) => void,
) {
  const field = el("select");
  for (const [v, label] of values) field.add(new Option(label, v));
  field.value = value;
  field.onchange = () => run(field.value);
  return field;
}
export function pages<T>(
  items: T[],
  render: (item: T) => HTMLElement,
  limit = 10,
) {
  const node = stack();
  let offset = 0;
  function show(start: number) {
    offset = start;
    const list = el(
      "div",
      "list",
      ...items.slice(start, start + limit).map(render),
    );
    if (!items.length) list.append(note("該当する記録がありません。"));
    node.replaceChildren(list);
    if (items.length > limit) {
      const prev = button("前へ", () => show(offset - limit));
      const next = button("次へ", () => show(offset + limit));
      prev.disabled = start === 0;
      next.disabled = start + limit >= items.length;
      node.append(
        row(
          prev,
          small(
            `${start + 1}–${Math.min(items.length, start + limit)} / ${items.length}`,
          ),
          next,
        ),
      );
    }
  }
  show(0);
  return node;
}

export type Vault = { vault_id: string; vault_path: string; project_id: null };
export type Scope =
  | { project_path: string; project_id: string; vault_context?: never }
  | { project_path: null; vault_context: Vault; project_id?: never };
export type Project = {
  project_id: string;
  name: string;
  summary: string;
  tags: string[];
  technologies: string[];
  updated_at: string;
};
export type Tab = "handoff" | "memory" | "tags" | "manage";
export type Route = {
  tab: Tab;
  tag?: string;
  query?: string;
  all?: boolean;
  filter?: string;
  notice?: string;
};
export type Session = {
  scope?: Scope;
  navigate: (route: Route) => void;
  verify: () => Promise<void>;
};
export function context(scope: Scope) {
  return scope.vault_context
    ? { project_path: null, vault_context: scope.vault_context }
    : { project_path: scope.project_path };
}

// Each navigation or selection owns a fresh DOM subtree. An old request can
// finish, but may never replace the current detail or trigger a follow-up.
export class View {
  constructor(
    readonly node: HTMLElement,
    readonly session: Session,
  ) {}
  async request<T>(name: string, args: Record<string, unknown> = {}) {
    if (!this.node.isConnected) throw Error("表示先が変わりました。");
    const result = await call<T>(name, args);
    if (!this.node.isConnected) throw Error("表示先が変わりました。");
    return result;
  }
  async load(render: (view: View) => Promise<void>, focus = false) {
    const panel = stack(note("読み込み中…"));
    this.node.replaceChildren(panel);
    if (focus) {
      this.node.tabIndex = -1;
      this.node.focus({ preventScroll: true });
      if (matchMedia("(max-width:650px)").matches)
        this.node.scrollIntoView({ block: "start" });
    }
    try {
      await this.session.verify();
      if (!panel.isConnected) return;
      const content = stack();
      content.hidden = true;
      panel.append(content);
      await render(new View(content, this.session));
      await this.session.verify();
      panel.firstElementChild?.remove();
      content.hidden = false;
    } catch (error) {
      panel.replaceChildren(
        errorMessage(error),
        button("再読み込み", () => this.load(render)),
      );
    }
  }
  split() {
    const list = el("aside");
    const detail = el("article");
    list.ariaLabel = "一覧";
    detail.ariaLive = "polite";
    this.node.replaceChildren(el("div", "split", list, detail));
    return { list, detail: new View(detail, this.session) };
  }
}

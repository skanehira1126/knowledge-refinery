import { App } from "@modelcontextprotocol/ext-apps";

const app = new App(
  { name: "Knowledge Refinery", version: "1.0.0" },
  { availableDisplayModes: ["fullscreen", "inline"] },
);
export async function connect() {
  const theme = () =>
    (document.documentElement.style.colorScheme =
      app.getHostContext()?.theme ?? "light dark");
  app.onhostcontextchanged = theme;
  await app.connect();
  theme();
}

export async function call<T>(
  name: string,
  args: Record<string, unknown> = {},
): Promise<T> {
  const result = await app.callServerTool({
    name: "refinery_" + name,
    arguments: args,
  });
  if (result.isError || !result.structuredContent) {
    const first = result.content?.[0];
    throw Error(
      first?.type === "text" ? first.text : "サーバーの応答を確認できません。",
    );
  }
  const data = result.structuredContent;
  return ("result" in data ? data.result : data) as T;
}

export async function draft(text: string) {
  if (!app.getHostCapabilities()?.experimental?.["openai/message"])
    return false;
  const params = {
    role: "user" as const,
    content: [{ type: "text" as const, text }],
    _meta: { "openai/message": { target: "new", send: false } },
  };
  const result = await app.sendMessage(params);
  return !result.isError;
}

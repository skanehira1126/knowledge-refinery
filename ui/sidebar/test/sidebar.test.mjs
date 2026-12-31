import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { test } from "node:test";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import { chromium } from "playwright";

async function fixture(t) {
  const dir = mkdtempSync(join(tmpdir(), "kr-sidebar-"));
  const vault = join(dir, "vault");
  const repos = [join(dir, "alpha"), join(dir, "beta")];
  const command = resolve("../../.venv/bin/knowledge-refinery");
  const env = { ...process.env, REFINERY_CONFIG: join(dir, "config.yaml") };
  delete env.REFINERY_VAULT;
  execFileSync(command, ["vault", "init", "--root", vault], { env, cwd: dir });
  for (const cwd of repos) {
    mkdirSync(cwd);
    execFileSync(
      command,
      [
        "project",
        "setup",
        "--vault",
        vault,
        "--project-id",
        cwd === repos[0] ? "alpha" : "beta",
      ],
      { cwd, env },
    );
  }
  const client = new Client({ name: "sidebar-test", version: "1" });
  await client.connect(
    new StdioClientTransport({
      command,
      args: ["mcp", "serve"],
      cwd: dir,
      env,
      stderr: "ignore",
    }),
  );
  t.after(async () => {
    await client.close();
    rmSync(dir, { recursive: true, force: true });
  });
  const browser = await chromium.launch({
    channel: process.env.PLAYWRIGHT_CHANNEL,
  });
  t.after(() => browser.close());
  const call = async (name, args = {}) => {
    const result = await client.callTool({
      name: "refinery_" + name,
      arguments: args,
    });
    assert.ok(!result.isError, result.content[0]?.text);
    return result.structuredContent;
  };
  const launch = (await client.listTools()).tools.find(
    (tool) => tool.name === "refinery_open_sidebar",
  );
  await call("open_sidebar");
  const {
    contents: [{ text: html }],
  } = await client.readResource({ uri: launch._meta.ui.resourceUri });
  const messages = [],
    calls = [];
  // Only the host is simulated. Tool calls, content, metadata and the iframe SDK
  // round-trip through the same stdio server and HTML that the plugin ships.
  async function open({
    draft = true,
    width = 960,
    theme = "light",
    intercept,
  } = {}) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    page.setDefaultTimeout(5000);
    page.on("pageerror", (e) => assert.fail(e));
    await page.exposeFunction("rpc", async ({ method, params }) => {
      if (method === "ui/initialize")
        return {
          protocolVersion: params.protocolVersion,
          hostInfo: { name: "host-test", version: "1" },
          hostCapabilities: {
            serverTools: {},
            message: { text: {} },
            experimental: draft ? { "openai/message": {} } : {},
          },
          hostContext: { theme, displayMode: "fullscreen" },
        };
      if (method === "tools/call") {
        calls.push(params.name);
        const overridden = await intercept?.(params);
        return overridden ?? client.callTool(params);
      }
      if (method === "ui/message") {
        messages.push(params);
        return {};
      }
      throw Error("Unexpected request " + method);
    });
    await page.setContent(
      '<iframe style="border:0;width:100%;height:850px"></iframe>',
    );
    await page.evaluate((html) => {
      const frame = document.querySelector("iframe");
      window.addEventListener("message", async (event) => {
        const request = event.data;
        if (
          event.source !== frame.contentWindow ||
          request.id === undefined ||
          !request.method
        )
          return;
        const result = await window.rpc(request);
        frame.contentWindow.postMessage(
          { jsonrpc: "2.0", id: request.id, result },
          "*",
        );
      });
      frame.srcdoc = html;
    }, html);
    const ui = page.frameLocator("iframe");
    await ui.getByText("引き継ぎ", { exact: true }).waitFor();
    return {
      ui,
      page,
      click: (name) => ui.getByRole("button", { name, exact: true }).click(),
    };
  }
  return { dir, vault, repos, call, open, messages, calls };
}
test("引き継ぎを再取得し、対応ホストでだけ未送信の新規下書きを作る", async (t) => {
  const { repos, call, messages, open, calls } = await fixture(t);
  for (const [i, project_path] of repos.entries())
    await call("create_handoff", {
      project_path,
      title: "資料" + i,
      handoff_id: "same",
      goal: "テスト",
      done_when: "完了",
      body: "<img src=x>保留" + i,
    });
  const { ui, click } = await open();
  await ui.getByText("資料1").click();
  await ui.getByText("<img src=x>保留1").waitFor();
  assert.equal(await ui.locator("img").count(), 0);
  assert.deepEqual(messages, []);
  await click("再開依頼を下書き");
  await ui.getByText(/新しいチャットに下書き/).waitFor();
  assert.equal(messages.length, 1);
  assert.deepEqual(messages[0]._meta["openai/message"], {
    target: "new",
    send: false,
  });
  assert.match(
    messages[0].content[0].text,
    /^\$refinery-handoff .*project_id=beta.*handoff_id=same/,
  );
  assert.doesNotMatch(messages[0].content[0].text, /保留/);
  const fallback = await open({ draft: false, width: 340, theme: "dark" });
  await fallback.ui.getByText("資料0").click();
  await fallback.click("再開依頼を下書き");
  assert.match(
    await fallback.ui.getByLabel("再開依頼の下書き").inputValue(),
    /project_id=alpha/,
  );
  assert.equal(messages.length, 1);
  assert.ok(
    !calls.some(
      (name) =>
        name.includes("issue") ||
        name.includes("archive") ||
        name.includes("create"),
    ),
  );
  const { header } = await call("get_handoff", {
    project_id: "beta",
    handoff_id: "same",
  });
  await ui.locator("aside").getByText("資料1").click();
  await ui.getByText("再開依頼を下書き").waitFor();
  await call("archive_handoff", {
    project_path: repos[1],
    handoff_id: "same",
    expected_updated_at: header.updated_at,
  });
  await click("再開依頼を下書き");
  await ui.getByText(/資料が変更/).waitFor();
  assert.equal(messages.length, 1);
});

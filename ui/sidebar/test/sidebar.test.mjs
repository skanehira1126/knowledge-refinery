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

async function seed({ call, repos }) {
  const [project_path, other] = repos;
  const define = async (tag, description) => {
    const { taxonomy_updated_at } = await call("browse_knowledge_tags", {
      project_path,
    });
    await call("update_tag_description", {
      project_path,
      tag,
      description,
      expected_updated_at: taxonomy_updated_at,
    });
  };
  await define("domain/data", "データ");
  await define("tech/postgres", "旧表記");
  await define("tech/postgresql", "DB");
  const tags = ["domain/data", "tech/postgres"];
  const trial = {
    title: "移行試行",
    purpose: "動作確認",
    status: "completed",
    body: "照合済み",
    evidence: [
      {
        type: "file",
        path: "report.md",
        git_state: "untracked",
        retention: "reference",
      },
    ],
    tags,
    experience_id: "trial",
  };
  await call("record_experience", { project_path: other, ...trial });
  await call("record_experience", {
    ...trial,
    project_path,
    title: "別の検証",
    tags: ["domain/data", "tech/postgresql"],
  });
  await call("record_memory", {
    project_path,
    title: "移行原則",
    summary: "確認結果",
    source_experiences: ["alpha/trial", "beta/trial"],
    tags: [...tags, "tech/postgresql"],
    shared: true,
    memory_id: "decision",
  });
  return { define, trial };
}
async function repo({ ui, click }, path, tab) {
  await click(tab);
  await ui.getByLabel("参照元リポジトリ").fill(path);
  await click("リポジトリを確認");
}
test("共有原則と別プロジェクトの試行を往復し、タグを編集する", async (t) => {
  const fx = await fixture(t);
  const { define, trial } = await seed(fx);
  const { call, open, repos, calls } = fx;
  const project_path = repos[0];
  for (let i = 0; i < 10; i++)
    await call("record_experience", {
      ...trial,
      title: "移行" + i,
      project_path,
      experience_id: "trial-" + i,
      tags: ["domain/data"],
    });
  const app = await open();
  const { ui, click } = app;
  await repo(app, project_path, "原則と根拠");
  const search = ui.getByPlaceholder("タイトルや本文を検索");
  await search.fill("移行");
  await search.press("Enter");
  await click("次へ");
  await ui.getByText("移行原則", { exact: true }).click();
  await click("beta/trial");
  await ui.getByText("report.md").waitFor();
  await click("共有原則 · 移行原則");
  await click("tech/postgres");
  await ui.getByText(/配下を含む 1 件/).waitFor();
  await click("このタグを管理");
  const description = ui.getByRole("textbox", { name: "説明", exact: true });
  await description.fill("新しい入力");
  await define("tech/postgres", "別の更新");
  await click("説明を保存");
  await ui.getByText(/最新の説明\s*別の更新/).waitFor();
  assert.equal(await description.inputValue(), "新しい入力");
  await click("最新の版を確認して編集を続ける");
  await click("説明を保存");
  await ui.getByText(/辞書に保存し/).waitFor();
  assert.equal(await description.inputValue(), "新しい入力");
  const original = await call("get_memory", {
    project_path,
    memory_id: "decision",
    scope: "shared",
  });
  const child = ui.locator("details").filter({ hasText: "子タグを追加" });
  await child.locator("summary").click();
  await child.getByLabel("子タグ名").fill("child");
  await child.getByLabel("説明").fill("子の説明");
  await child.getByRole("button", { name: "タグを登録" }).click();
  await ui
    .getByRole("heading", { name: "tech/postgres/child", exact: true })
    .waitFor();
  assert.deepEqual(
    await call("get_memory", {
      project_path,
      memory_id: "decision",
      scope: "shared",
    }),
    original,
  );
  await ui.getByLabel("棚卸し").selectOption("zero");
  await ui.locator("aside").getByText("tech/postgres/child").waitFor();
  assert.equal(
    calls.filter((c) => c === "refinery_sidebar_tag_inventory").length,
    1,
  );
  await click("参照元を変更");
  await ui.getByLabel("参照元リポジトリ").fill(fx.dir);
  await click("リポジトリを確認");
  await ui.getByRole("alert").waitFor();
  assert.ok(!calls.includes("refinery_vault_status"));
});
test("通信の再試行と参照元変更後の遅延応答を分離する", async (t) => {
  const fx = await fixture(t);
  await seed(fx);
  let retry = true;
  const pending = Promise.withResolvers();
  const requested = Promise.withResolvers();
  const app = await fx.open({
    intercept: async ({ name }) => {
      if (name === "refinery_list_handoffs" && retry) {
        retry = false;
        return {
          isError: true,
          content: [{ type: "text", text: "読み取りエラー" }],
        };
      }
      if (name === "refinery_get_memory") {
        requested.resolve();
        await pending.promise;
      }
    },
  });
  const { ui, click } = app;
  await ui.getByText("読み取りエラー").waitFor();
  await click("再読み込み");
  await ui.getByText("該当する記録がありません。").waitFor();
  await repo(app, fx.repos[0], "原則と根拠");
  await ui.getByText("移行原則").click();
  await requested.promise;
  await click("参照元を変更");
  pending.resolve();
  await ui.getByLabel("参照元リポジトリ").fill(fx.repos[1]);
  await click("リポジトリを確認");
  await ui.getByText("移行試行").waitFor();
  assert.equal(await ui.getByText("beta/trial", { exact: true }).count(), 0);
});

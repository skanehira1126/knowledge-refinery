import { build } from "esbuild";
import { readFile, writeFile } from "node:fs/promises";

const output = "../../src/knowledge_refinery/data/sidebar/index.html";
const { outputFiles } = await build({
  entryPoints: ["main.ts", "sidebar.css"],
  bundle: true,
  write: false,
  outdir: "out",
  target: "es2022",
  minify: true,
  legalComments: "inline",
});
const [js, css] = ["js", "css"].map(
  (ext) => outputFiles.find((f) => f.path.endsWith("." + ext)).text,
);
// Include notices for the libraries linked into the browser bundle.
const licenses = await Promise.all(
  ["@modelcontextprotocol/ext-apps", "@modelcontextprotocol/sdk", "zod"].map(
    async (name) =>
      name +
      "\n" +
      (await readFile("node_modules/" + name + "/LICENSE", "utf8")),
  ),
);
const html = `<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Knowledge Refinery</title><style>${css}</style></head>
<body><header><svg width="30" height="30" viewBox="0 0 28 28" aria-hidden="true">
<rect width="28" height="28" rx="8" fill="var(--ink)"/>
<g fill="none" stroke="var(--paper)" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round">
<path d="m5.9 10 8.1-4.2 8.1 4.2-8.1 4.2z" fill="var(--paper)"/>
<path d="m5.9 14.2 8.1 4.2 8.1-4.2m-16.2 4.1 8.1 4.2 8.1-4.2"/></g></svg>
<strong>Knowledge Refinery</strong><small id="version">接続中…</small></header>
<nav aria-label="表示する資料"></nav><main></main>
<script>${js.replaceAll(/<\/script/gi, "<\\/script")}</script>
<!--${licenses.join("\n").replaceAll("-->", "--&gt;")}--></body></html>
`;
if (process.argv.includes("--check")) {
  if ((await readFile(output, "utf8")) !== html)
    throw Error("Sidebar bundle is stale. Run npm run build.");
} else await writeFile(output, html);

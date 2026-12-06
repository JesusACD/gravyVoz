import { build } from "esbuild";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.join(__dirname, "src");
const distDir = path.join(__dirname, "dist");

const result = await build({
  entryPoints: [path.join(srcDir, "app.ts")],
  bundle: true,
  minify: true,
  format: "iife",
  platform: "browser",
  target: ["es2022"],
  write: false,
});

const jsCode = result.outputFiles[0].text;
const cssCode = await fs.readFile(path.join(srcDir, "styles.css"), "utf-8");
const templateHtml = await fs.readFile(path.join(srcDir, "template.html"), "utf-8");

const finalHtml = templateHtml
  .replace("/*__INLINE_CSS__*/", () => cssCode)
  .replace("/*__INLINE_JS__*/", () => jsCode);

await fs.mkdir(distDir, { recursive: true });
const outFile = path.join(distDir, "app.html");
await fs.writeFile(outFile, finalHtml, "utf-8");

const stats = await fs.stat(outFile);
console.log(`Built ${outFile} (${(stats.size / 1024).toFixed(1)} KiB)`);

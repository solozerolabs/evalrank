// Render one GLB from fixed views with render.html in headless Chromium (WebGL on SwiftShader).
//
//   node render.mjs <model.glb> <out-dir> '<views JSON: [{"id","yaw","pitch"}]>'
//
// Writes <out-dir>/<view id>.jpg for each view and prints their paths. Serves only this folder's
// render.html, its pinned three.js and the one GLB, from a loopback port.
import { readFile, writeFile, mkdir } from "node:fs/promises";
import { createServer } from "node:http";
import { dirname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const HERE = dirname(fileURLToPath(import.meta.url));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".glb": "model/gltf-binary" };
const [glbPath, outDir, viewsJson] = process.argv.slice(2);
if (!glbPath || !outDir || !viewsJson) {
  console.error("usage: node render.mjs <model.glb> <out-dir> '<views JSON>'");
  process.exit(2);
}
const views = JSON.parse(viewsJson);
const glb = await readFile(glbPath);

const server = createServer(async (req, res) => {
  const path = normalize(decodeURIComponent(new URL(req.url, "http://x").pathname));
  try {
    const body = path === "/model.glb" ? glb : (path === "/render.html" || path.startsWith("/node_modules/three/")) ? await readFile(join(HERE, path)) : null;
    if (body === null) throw new Error("not served");
    res.writeHead(200, { "Content-Type": TYPES[path.slice(path.lastIndexOf("."))] || "application/octet-stream" });
    res.end(body);
  } catch {
    res.writeHead(404); res.end();
  }
});
await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({ args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
try {
  const page = await browser.newPage({ viewport: { width: 512, height: 512 } });
  const errors = [];
  page.on("pageerror", err => errors.push(String(err)));
  await page.goto(`http://127.0.0.1:${server.address().port}/render.html`);
  await page.waitForFunction(() => window.ready === true, null, { timeout: 30_000 });
  const shots = await page.evaluate(v => window.shoot(v), views);
  if (errors.length) throw new Error(errors.join("; "));
  await mkdir(outDir, { recursive: true });
  for (const view of views) {
    const path = join(outDir, `${view.id}.jpg`);
    await writeFile(path, Buffer.from(shots[view.id].split(",", 2)[1], "base64"));
    console.log(path);
  }
} finally {
  await browser.close();
  server.close();
}

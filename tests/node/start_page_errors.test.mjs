// Start page against the REAL review_server (temp folders, free port from 19170 on, headless and muted, no network
// besides 127.0.0.1). The page asks /api/state every few seconds and redraws; an answer to a click must still be on
// screen after that redraw. Run: node --test tests/node/start_page_errors.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { launchBrowser } from "../../node/browser.mjs";
import { t } from "../../node/i18n.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");

const portFree = (p) => new Promise((res) => {
  const s = net.createServer(); s.once("error", () => res(false)); s.listen(p, "127.0.0.1", () => s.close(() => res(true)));
});

test("continuing a run without an uploaded export says why, and the answer outlasts the next redraw", async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "tts-start-"));
  const data = path.join(tmp, "data"), state = path.join(tmp, "state");
  fs.mkdirSync(data); fs.mkdirSync(state);
  // a run started in the terminal that stopped early: favorites.json, no classification.json, nothing uploaded
  fs.writeFileSync(path.join(data, "favorites.json"), JSON.stringify([{ music_id: "501" }, { music_id: "502" }]));
  const env = { ...process.env, TTS_DATA_DIR: data, TTS_STATE_DIR: state, TTS_ENV_FILE: path.join(state, "settings.txt"),
    TTS_QUIET: "1", TTS_LANG: "en" };
  let port = 19170;  // this project's test ports: 19100-19199
  while (!(await portFree(port))) port++;
  const server = spawn(python, ["-m", "tiktok_to_spotify.review_server", "--port", String(port)], { cwd: root, env, stdio: "ignore" });
  const base = `http://127.0.0.1:${port}/`;
  const browser = await launchBrowser();
  try {
    for (let i = 0; i < 50; i++) { try { if ((await fetch(base)).ok) break; } catch { /* not up yet */ } await new Promise((r) => setTimeout(r, 200)); }
    const ctx = await browser.newContext({ locale: "en-US", viewport: { width: 1280, height: 900 } });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + "#export");
    const resume = page.locator("#run-acts button", { hasText: t("web.resume", {}, "en") });
    await resume.waitFor();

    const runAnswers = [];
    let stateCalls = 0;
    page.on("response", (r) => {
      if (r.url().endsWith("/api/run")) runAnswers.push(r.status());
      if (r.url().endsWith("/api/state")) stateCalls++;
    });
    await resume.click();
    await page.waitForTimeout(6500);  // the page asks /api/state again right after the click and then every 5 s

    assert.deepEqual(runAnswers, [400]);
    assert.ok(stateCalls >= 2, `the page redrew ${stateCalls} times after the click`);
    const msg = page.locator("#run-msg");
    assert.ok(await msg.isVisible());
    assert.ok((await msg.innerText()).includes(t("web.no_upload", {}, "en")), await msg.innerText());
    // the buttons are still there to try again after uploading
    assert.ok(await resume.isVisible());
    await ctx.close();
  } finally {
    await browser.close();
    server.kill();
    fs.rmSync(tmp, { recursive: true, force: true });  // the test's own temp folder
  }
});

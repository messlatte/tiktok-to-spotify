// Review page against the REAL review_server (temp data folder, free port from 19160 on, headless and muted, no network
// besides 127.0.0.1; Spotify embeds are a local stand-in). Pasting a link: what is POSTed, what decisions.json holds,
// what the page shows after a reload, and that A keeps the pasted song (never silently the old suggestion).
// Run: node --test tests/node/review_server_flow.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { launchBrowser } from "../../node/browser.mjs";
import { t } from "../../node/i18n.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const SUGGESTED = "1".repeat(22), PASTED = "9".repeat(22);

const portFree = (p) => new Promise((res) => {
  const s = net.createServer(); s.once("error", () => res(false)); s.listen(p, "127.0.0.1", () => s.close(() => res(true)));
});

test("a pasted song stays the pasted song: POST, decisions.json, the pill after a reload, and A afterwards", async () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "tts-flow-"));
  const tiktok = (title) => ({ title, authorName: "x", original: true, duration: 30, audio_file: null, cover_file: null });
  const classification = [
    { music_id: "401", category: "check", reason: { code: "upload_mapped", params: {} }, tiktok: tiktok("Sound 1"),
      candidate: { spotify_id: SUGGESTED, title: "Song", artists: ["B"], album: null, year: null, has_data: true } },
    { music_id: "402", category: "check", reason: { code: "upload_mapped", params: {} }, tiktok: tiktok("Sound 2"),
      candidate: { spotify_id: "2".repeat(22), title: "Song 2", artists: ["B"], album: null, year: null, has_data: true } },
  ];
  fs.writeFileSync(path.join(data, "classification.json"), JSON.stringify(classification));
  const env = { ...process.env, TTS_DATA_DIR: data, TTS_QUIET: "1", TTS_LANG: "en" };
  const built = spawnSync(python, ["-m", "tiktok_to_spotify.review_page"], { cwd: root, env, encoding: "utf-8" });
  assert.equal(built.status, 0, built.stderr);
  let port = 19160;  // this project's test ports: 19100-19199
  while (!(await portFree(port))) port++;
  const server = spawn(python, ["-m", "tiktok_to_spotify.review_server", "--port", String(port)], { cwd: root, env, stdio: "ignore" });
  const base = `http://127.0.0.1:${port}/`;
  const decisions = () => { try { return JSON.parse(fs.readFileSync(path.join(data, "decisions.json"), "utf-8")); } catch { return {}; } };
  const browser = await launchBrowser();
  try {
    for (let i = 0; i < 50; i++) { try { if ((await fetch(base)).ok) break; } catch { /* not up yet */ } await new Promise((r) => setTimeout(r, 200)); }
    const ctx = await browser.newContext({ locale: "en-US", viewport: { width: 1280, height: 900 } });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    await ctx.route("https://open.spotify.com/embed/**", (r) => r.fulfill({ contentType: "text/html", body: "<!doctype html>" }));
    const page = await ctx.newPage();
    const posts = [];
    page.on("request", (q) => { if (q.method() === "POST") posts.push(JSON.parse(q.postData())); });
    await page.goto(base + "review.html#recognized/1");
    await page.waitForFunction(() => document.querySelector("article.card.current")?.dataset.id === "401");

    await page.click("article.card.current .actions [data-other]");
    await page.fill("article.card.current .paste input", `https://open.spotify.com/track/${PASTED}?si=x`);
    await page.click("article.card.current button[data-action=paste]");
    await page.waitForFunction(() => document.querySelector('article.card[data-id="401"] .pill'));
    assert.deepEqual(posts.at(-1), { music_id: "401", action: "add", spotify_id: PASTED });
    assert.equal(decisions()["401"].spotify_id, PASTED);
    const pasted = t("page.status_will_add_pasted", {}, "en");
    assert.equal(await page.textContent('article.card[data-id="401"] .status .pill span'), pasted);

    // reload: the same pill, and the suggestion's Add is not shown as the chosen button
    await page.reload();
    await page.waitForFunction(() => document.querySelector('article.card[data-id="401"] .pill'));
    assert.equal(await page.textContent('article.card[data-id="401"] .status .pill span'), pasted);
    assert.equal(await page.getAttribute('article.card[data-id="401"] button[data-action=add]', "aria-pressed"), "false");

    // A on that sound sends one NEW request that adds the pasted song again, never the old suggestion
    const beforeA = posts.length;
    await page.keyboard.press("a");
    for (let i = 0; i < 40 && posts.length === beforeA; i++) await page.waitForTimeout(50);
    await page.waitForTimeout(200);  // a second request would show up here
    assert.equal(posts.length, beforeA + 1, "A must send exactly one new request");
    assert.deepEqual(posts.at(-1), { music_id: "401", action: "add", spotify_id: PASTED });
    assert.equal(decisions()["401"].spotify_id, PASTED);

    // to go back to the suggestion: undo first, then A
    await page.goto(base + "review.html#recognized/1");
    await page.waitForFunction(() => document.querySelector("article.card.current")?.dataset.id === "401");
    await page.click('article.card[data-id="401"] [data-undo-last]');
    await page.waitForFunction(() => !document.querySelector('article.card[data-id="401"] .pill'));
    assert.equal(decisions()["401"].action, "reset");
    await page.keyboard.press("a");
    await page.waitForFunction(() => document.querySelector('article.card[data-id="401"] .pill'));
    assert.equal(decisions()["401"].spotify_id, SUGGESTED);
    await ctx.close();
  } finally {
    await browser.close();
    server.kill();
    fs.rmSync(data, { recursive: true, force: true });  // the test's own temp folder
  }
});

test("A, S, Z and the decide buttons do nothing until /api/decisions has answered", async () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "tts-early-"));
  const tiktok = (title) => ({ title, authorName: "x", original: true, duration: 30, audio_file: null, cover_file: null });
  fs.writeFileSync(path.join(data, "classification.json"), JSON.stringify([
    { music_id: "401", category: "check", reason: { code: "upload_mapped", params: {} }, tiktok: tiktok("Sound 1"),
      candidate: { spotify_id: SUGGESTED, title: "Song", artists: ["B"], album: null, year: null, has_data: true } },
  ]));
  const env = { ...process.env, TTS_DATA_DIR: data, TTS_QUIET: "1", TTS_LANG: "en" };
  const built = spawnSync(python, ["-m", "tiktok_to_spotify.review_page"], { cwd: root, env, encoding: "utf-8" });
  assert.equal(built.status, 0, built.stderr);
  let port = 19180;
  while (!(await portFree(port))) port++;
  const server = spawn(python, ["-m", "tiktok_to_spotify.review_server", "--port", String(port)], { cwd: root, env, stdio: "ignore" });
  const base = `http://127.0.0.1:${port}/`;
  const browser = await launchBrowser();
  try {
    for (let i = 0; i < 50; i++) { try { if ((await fetch(base)).ok) break; } catch { /* not up yet */ } await new Promise((r) => setTimeout(r, 200)); }
    const ctx = await browser.newContext({ locale: "en-US", viewport: { width: 1280, height: 900 } });
    let answered = false;
    await ctx.route("**/*", async (r) => {
      const u = r.request().url();
      if (!u.startsWith(base)) return r.abort();
      if (u.endsWith("/api/decisions")) { await new Promise((res) => setTimeout(res, 1500)); answered = true; }
      return r.continue();
    });
    await ctx.route("https://open.spotify.com/embed/**", (r) => r.fulfill({ contentType: "text/html", body: "<!doctype html>" }));
    const page = await ctx.newPage();
    const posts = [];
    page.on("request", (q) => { if (q.method() === "POST") posts.push(JSON.parse(q.postData())); });
    await page.goto(base + "review.html#recognized/1", { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => document.querySelector("article.card.current")?.dataset.id === "401");
    for (const key of ["a", "s", "z"]) await page.keyboard.press(key);
    await page.click("article.card.current button[data-action=add]");
    await page.click("article.card.current button[data-action=skip]");
    await page.waitForTimeout(300);
    assert.equal(answered, false, "the test pressed the keys too late");
    assert.deepEqual(posts, [], "nothing may be sent before the saved decisions are known");

    // once the answer is in, A works as usual
    for (let i = 0; i < 60 && !answered; i++) await page.waitForTimeout(50);
    await page.waitForTimeout(200);
    await page.keyboard.press("a");
    for (let i = 0; i < 40 && !posts.length; i++) await page.waitForTimeout(50);
    assert.deepEqual(posts, [{ music_id: "401", action: "add", spotify_id: SUGGESTED }]);
    await ctx.close();
  } finally {
    await browser.close();
    server.kill();
    fs.rmSync(data, { recursive: true, force: true });  // the test's own temp folder
  }
});

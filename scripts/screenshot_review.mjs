// Dev tool: screenshots of the review page (390x844 and 1280x900, light and dark) with a plain headless browser, muted,
// fresh context. Starts the review server itself on a free port, on a TEMPORARY COPY of the data folder you give
// (so test clicks never write real decisions; the given folder is only read, and the script checks that it stayed
// unchanged). It also checks overflow, audio (do the clips load?), Spotify embeds (only after a click) and the
// decision buttons (do they write decisions.json?). The data folder needs a built review.html.
// Usage: node scripts/screenshot_review.mjs <data-folder> [output-folder] [file-prefix]
// Output: PNG files in the output folder (default <repository>/screenshots) and a JSON report on stdout.
// Dev tool: its messages are plain English on purpose (not part of the translated catalogs).
import { spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { launchBrowser } from "../node/browser.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const given = process.argv[2];
if (!given || !fs.existsSync(path.join(given, "review.html"))) {
  console.error("Usage: node scripts/screenshot_review.mjs <data-folder with review.html> [output-folder] [file-prefix]");
  process.exit(1);
}
const outDir = path.resolve(process.argv[3] || path.join(root, "screenshots"));
const prefix = process.argv[4] || "review";
fs.mkdirSync(outDir, { recursive: true });

// Signature of the given folder (relative path, size, mtime) before and after: proves it was only read.
function signature(dir) {
  const out = [];
  const walk = (d) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else { const s = fs.statSync(p); out.push(`${path.relative(dir, p)}|${s.size}|${s.mtimeMs}`); }
    }
  };
  walk(dir);
  return out.sort().join("\n");
}
const signatureBefore = signature(given);

const copy = fs.mkdtempSync(path.join(os.tmpdir(), "tts-review-"));
fs.cpSync(given, copy, { recursive: true });
for (const f of ["decisions.json", "review-server.pid"]) fs.rmSync(path.join(copy, f), { force: true });

const freePort = () => new Promise((resolve, reject) => {
  const s = net.createServer();
  s.once("error", reject);
  s.listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => resolve(port)); });
});
const port = await freePort();
const server = spawn("python", ["-m", "tiktok_to_spotify.review_server", "--port", String(port)], {
  cwd: root,
  env: { ...process.env, TTS_DATA_DIR: copy, TTS_QUIET: "1" },
  stdio: "ignore",
});
const base = `http://127.0.0.1:${port}/`;
let up = false;
for (let i = 0; i < 50 && !up; i++) {
  try { up = (await fetch(base)).ok; } catch { /* not up yet */ }
  if (!up) await new Promise((r) => setTimeout(r, 200));
}
if (!up) { server.kill(); console.error(`The review server did not answer on ${base}`); process.exit(1); }

const report = {};
const browser = await launchBrowser();
try {
  for (const scheme of ["light", "dark"]) {
    for (const [name, w, h] of [["390", 390, 844], ["1280", 1280, 900]]) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, locale: "en-US", colorScheme: scheme });
      const page = await ctx.newPage();
      await page.goto(base, { waitUntil: "load" });
      const key = `${name}-${scheme}`;
      const embedFrames = () => page.frames().filter((f) => f.url().includes("open.spotify.com/embed"));

      // Spotify players load only on a click; only two, because ~600 at once get answered with 429 (observed 2026-12-06).
      const loadButtons = await page.locator("button.spotify-load").count();
      const embedsBeforeClick = embedFrames().length;
      // the page shows one sound at a time, so the second button is clicked in the DOM (it is not on screen)
      for (const button of (await page.locator("button.spotify-load").all()).slice(0, 2)) await button.dispatchEvent("click");
      await page.waitForTimeout(3000);
      for (const f of embedFrames()) await f.locator("text=Save on Spotify").first().waitFor({ timeout: 8000 }).catch(() => {});
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.waitForTimeout(1500);

      const audio = await page.evaluate(async () => {
        const out = [];
        // one check player per file, released afterwards: Chrome allows only about 1,000 open media players per page
        // (observed 2026-12-06: 1,000 loaded, the other 274 reported error 4, one by one all loaded)
        for (const a of document.querySelectorAll("audio")) {
          const p = new Audio(); p.preload = "metadata"; p.src = a.getAttribute("src");
          await new Promise((res) => { p.onloadedmetadata = res; p.onerror = res; setTimeout(res, 5000); });
          out.push({ src: a.getAttribute("src"), duration: isFinite(p.duration) ? Math.round(p.duration * 10) / 10 : null, error: p.error ? p.error.code : null });
          p.removeAttribute("src"); p.load();
        }
        return out;
      });
      const embeds = [];
      for (const f of embedFrames()) {
        let text = "";
        try { text = (await f.locator("body").innerText({ timeout: 3000 })).replace(/\s+/g, " ").slice(0, 120); } catch (e) { text = "(not readable: " + String(e.message).split("\n")[0] + ")"; }
        embeds.push({ url: f.url().slice(0, 70), text });
      }
      const width = await page.evaluate(() => ({ scrollW: document.documentElement.scrollWidth, innerW: window.innerWidth }));
      const structure = await page.evaluate(() => ({
        cards: document.querySelectorAll("article.card").length,
        exactRows: document.querySelectorAll(".row[data-id]").length,
        sections: [...document.querySelectorAll("h2")].map((h) => h.textContent.trim()),
        volumeSlider: !!document.querySelector("#volume"),
        lang: document.documentElement.lang,
      }));
      // Full-page shot: Chrome draws iframes outside the window empty, so the window gets as tall as the page.
      await page.setViewportSize({ width: w, height: Math.min(await page.evaluate(() => document.documentElement.scrollHeight), 8000) });
      await page.waitForTimeout(4000);
      await page.screenshot({ path: path.join(outDir, `${prefix}-${name}-${scheme}.png`) });
      report[key] = {
        audio,
        audioFailed: audio.filter((a) => a.error !== null || a.duration === null).length,
        loadButtons,
        embedsBeforeClick,
        embedsAfterClick: embeds.length,
        embedsOnlyOnClick: embedsBeforeClick === 0 && embeds.length <= 2,
        embeds,
        overflowX: width.scrollW > width.innerW,
        width,
        ...structure,
      };
      await ctx.close();
    }
  }

  { // Decision buttons and the volume slider (after the clean shots), photographed at phone width.
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: "en-US" });
    const page = await ctx.newPage();
    await page.goto(base, { waitUntil: "load" });
    const decisionsPath = path.join(copy, "decisions.json");
    const idOf = (card) => card.getAttribute("data-id");
    const withCandidate = page.locator("article.card[data-candidate]:not([data-candidate=''])");
    const withoutCandidate = page.locator("article.card:not([data-candidate]), article.card[data-candidate='']");
    const expected = {};

    // exact rows can be taken back ("not this one"); that is a skip
    const rowButtons = page.locator(".row[data-id] button[data-action]");
    report.rowButtons = await rowButtons.count();
    if (report.rowButtons) {
      const row = page.locator(".row[data-id]").first();
      expected[await idOf(row)] = "skip";
      await rowButtons.first().dispatchEvent("click");
    }
    const addCard = withCandidate.nth(0);
    const skipCard = withCandidate.nth(1);
    if (await addCard.count()) { expected[await idOf(addCard)] = "add"; await addCard.locator('button[data-action="add"]').dispatchEvent("click"); }
    if (await skipCard.count()) { expected[await idOf(skipCard)] = "skip"; await skipCard.locator('button[data-action="skip"]').dispatchEvent("click"); }
    const pasteCard = withoutCandidate.first();
    if (await pasteCard.count()) {
      expected[await idOf(pasteCard)] = "add";
      await pasteCard.locator(".paste input").evaluate((el) => { el.value = "https://open.spotify.com/track/5pQnTr8LxZ2vWcY4mKd9Ha?si=abc"; });
      await pasteCard.locator('button[data-action="paste"]').dispatchEvent("click");
    }
    await page.waitForTimeout(1500);

    // volume: the slider value is remembered in localStorage (tts_volume)
    if (await page.locator("#volume").count()) {
      await page.locator("#volume").evaluate((el) => { el.value = "40"; el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true })); });
      report.volumeStored = await page.evaluate(() => localStorage.getItem("tts_volume"));
    }

    await page.reload({ waitUntil: "load" });
    await page.waitForTimeout(1000);
    const saved = fs.existsSync(decisionsPath) ? JSON.parse(fs.readFileSync(decisionsPath, "utf-8")) : {};
    report.expectedActions = expected;
    report.savedDecisions = saved;
    report.decisionsMatch = Object.keys(expected).length > 0 && Object.entries(expected).every(([id, action]) => saved[id]?.action === action);
    report.statusAfterReload = await page.evaluate(() => [...document.querySelectorAll(".status")].map((s) => s.textContent).filter(Boolean));
    report.volumeAfterReload = await page.evaluate(() => document.querySelector("#volume")?.value ?? null);
    await page.setViewportSize({ width: 390, height: Math.min(await page.evaluate(() => document.documentElement.scrollHeight), 8000) });
    await page.waitForTimeout(4000);
    await page.screenshot({ path: path.join(outDir, `${prefix}-states-390.png`) });
    await ctx.close();
  }
} finally {
  await browser.close();
  server.kill();
}
report.givenFolderUnchanged = signature(given) === signatureBefore;
console.log(JSON.stringify(report, null, 1));

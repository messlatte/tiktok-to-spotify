// TikTok metadata per favorite: opens https://www.tiktok.com/music/x-<id> in a plain, muted, headless browser
// (fresh context, no login, no cookies of yours, no stealth, no signatures) and reads the answer the page itself fetches
// from /api/music/detail/.
// Usage: node node/tiktok_metadata.mjs [--refetch] [--accept-missing] [--lang en|de]
// Reads <data>/favorites.json, writes <data>/tiktok/<id>.json (+ <data>/audio/<id>.mp3, <data>/cover/<id>.jpg).
// Resumable (skips existing files). Exit 2 on a captcha or 3 empty pages in a row.
// Environment: TTS_DATA_DIR (default <repository>/data), TTS_PAGE_URL and TTS_TEST_FAST (tests only), TTS_LANG.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { captchaDetected, buildEntry, pendingIds, fetchWithRetry, processAll, stopMessage, validId } from "./metadata_logic.mjs";
import { launchBrowser } from "./browser.mjs";
import { t, language } from "./i18n.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dataDir = process.env.TTS_DATA_DIR || path.join(root, "data");
const refetch = process.argv.includes("--refetch");
const acceptMissing = process.argv.includes("--accept-missing");
const cacheDir = path.join(dataDir, "tiktok");
// Only for tests against a local server: another page URL, short waits, no pause.
const pageUrl = process.env.TTS_PAGE_URL || "https://www.tiktok.com/music/x-{id}";
const fast = process.env.TTS_TEST_FAST === "1";

const stamp = () => new Date().toISOString().slice(11, 19);
const log = (line) => console.log(`[${stamp()}] ${line}`);

const favoritesPath = path.join(dataDir, "favorites.json");
if (!fs.existsSync(favoritesPath)) {
  console.error(t("metadata.favorites_missing", { path: favoritesPath }));
  process.exit(1);
}
const favorites = JSON.parse(fs.readFileSync(favoritesPath, "utf-8"));
fs.mkdirSync(cacheDir, { recursive: true });
fs.mkdirSync(path.join(dataDir, "audio"), { recursive: true });
fs.mkdirSync(path.join(dataDir, "cover"), { recursive: true });

const ids = pendingIds(favorites, cacheDir, refetch);
log(t("metadata.start", { count: favorites.length, total: favorites.length, pending: ids.length, flag: refetch ? " (--refetch)" : "" }));
if (ids.length === 0) process.exit(0);

const browser = await launchBrowser();
const ctx = await browser.newContext({ locale: language() === "de" ? "de-DE" : "en-US", viewport: { width: 1280, height: 900 } });
const page = await ctx.newPage();

async function fetchOnce(id, withMedia = true) {
  const waiting = page.waitForResponse((r) => r.url().includes("/api/music/detail/"), { timeout: fast ? 1000 : 25000 }).then((r) => r, () => null);
  let gotoError = null;
  try {
    await page.goto(pageUrl.replace("{id}", id), { waitUntil: "domcontentloaded", timeout: 45000 });
  } catch (e) {
    gotoError = e;
  }
  const answer = await waiting;
  await page.waitForTimeout(fast ? 300 : 1500);
  if (await captchaDetected(page)) return { status: "captcha" };
  if (!answer) {
    return gotoError?.name === "TimeoutError" || !gotoError
      ? { status: "timeout", reason: t("metadata.reason_timeout") }
      : { status: "empty", reason: String(gotoError?.message ?? t("metadata.reason_not_loadable")).split("\n")[0] };
  }
  let j;
  try { j = await answer.json(); } catch { return { status: "empty", reason: t("metadata.reason_no_json", { status: answer.status() }) }; }
  const entry = buildEntry(id, j);
  if (!entry) return { status: "empty", reason: t("metadata.reason_no_music_object", { status_code: j?.statusCode ?? "?" }) };
  if (entry.id !== String(id)) return { status: "empty", reason: t("metadata.reason_other_id", { id: entry.id }) };
  if (withMedia) await fetchMedia(entry);
  return { status: "ok", entry };
}

// Audio check: is playUrl reachable without cookies? If not, load it through the (fresh, anonymous) browser context.
// The result is stored in the entry (audio_check); the file lands in <data>/audio/<id>.mp3 when it could be loaded.
async function fetchMedia(e) {
  e.audio_check = null;
  e.audio_file = null;
  if (e.playUrl) {
    try {
      const r = await fetch(e.playUrl, { headers: { Range: "bytes=0-1023" }, signal: AbortSignal.timeout(20000) });
      await r.body?.cancel();
      e.audio_check = { status: r.status, type: r.headers.get("content-type"), public: (r.status === 200 || r.status === 206) && /audio|video|octet/.test(r.headers.get("content-type") || "") };
    } catch (err) {
      e.audio_check = { status: null, type: null, public: false, error: String(err.message ?? err) };
    }
    try {
      let buffer;
      if (e.audio_check.public) {
        const r = await fetch(e.playUrl, { signal: AbortSignal.timeout(30000) });
        buffer = Buffer.from(await r.arrayBuffer());
      } else {
        const r = await ctx.request.get(e.playUrl, { timeout: 30000 });
        if (!r.ok()) throw new Error(t("metadata.download_http", { status: r.status() }));
        buffer = await r.body();
      }
      fs.writeFileSync(path.join(dataDir, "audio", `${e.id}.mp3`), buffer);
      e.audio_file = `audio/${e.id}.mp3`;
    } catch (err) {
      e.audio_check.download_error = String(err.message ?? err);
    }
  }
  if (e.cover) {
    try {
      const r = await fetch(e.cover, { signal: AbortSignal.timeout(20000) });
      if (r.ok) {
        fs.writeFileSync(path.join(dataDir, "cover", `${e.id}.jpg`), Buffer.from(await r.arrayBuffer()));
        e.cover_file = `cover/${e.id}.jpg`;
      }
    } catch { /* the cover is only decoration */ }
  }
}

const save = (id, obj) => fs.writeFileSync(path.join(cacheDir, `${id}.json`), JSON.stringify(obj, null, 2), "utf-8");
const pause = () => new Promise((res) => setTimeout(res, fast ? 0 : 4000 + Math.random() * 4000));

// Start value for the control sound: a favorite that had music data in an earlier run.
function knownSound() {
  for (const f of favorites) {
    if (!validId(f.music_id)) continue;
    const p = path.join(cacheDir, `${f.music_id}.json`);
    if (!fs.existsSync(p)) continue;
    try {
      if (!JSON.parse(fs.readFileSync(p, "utf-8")).error) return String(f.music_id);
    } catch { /* broken cache file: next one */ }
  }
  return null;
}

const maxFailures = acceptMissing ? Infinity : 3;
const result = await processAll({
  ids,
  fetch: (id) => fetchWithRetry(fetchOnce, id),
  control: (id) => fetchWithRetry((x) => fetchOnce(x, false), id),
  controlId: knownSound(),
  save,
  pause,
  log,
  maxFailures,
});
await browser.close();
log(t("metadata.log_done", { fetched: result.fetched, failed: result.failed, controls: result.controls }));
if (result.exitCode) console.error(stopMessage(result, 3));
process.exit(result.exitCode);

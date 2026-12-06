// Tests for node/metadata_logic.mjs and node/tiktok_metadata.mjs, without TikTok (local test server, local HTML files).
// Run: node --test tests/node/metadata.test.mjs   (or through tests/test_metadata.py)
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";
import { spawn } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";
import { captchaDetected, buildEntry, pendingIds, fetchWithRetry, processAll, stopMessage, EXIT_STOP, validId } from "../../node/metadata_logic.mjs";
import { launchBrowser } from "../../node/browser.mjs";
import { setLanguage } from "../../node/i18n.mjs";

setLanguage("en");
const here = path.dirname(fileURLToPath(import.meta.url));
const script = path.join(here, "..", "..", "node", "tiktok_metadata.mjs");
const fix = (n) => pathToFileURL(path.join(here, "..", "fixtures", n)).href;
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), "tts-"));

// ---------- Captcha detection on local HTML files (real browser) ----------
test("captcha detection fires on a verify element, not on a normal page", async () => {
  const browser = await launchBrowser();
  try {
    const page = await (await browser.newContext()).newPage();
    await page.goto(fix("captcha.html"));
    assert.equal(await captchaDetected(page), true, "id=captcha-verify-container");
    await page.goto(fix("captcha_class.html"));
    assert.equal(await captchaDetected(page), true, "class containing captcha");
    await page.goto(fix("normal_page.html"));
    assert.equal(await captchaDetected(page), false, "normal page");
  } finally {
    await browser.close();
  }
});

// ---------- Helpers ----------
const ok = (id) => ({ status: "ok", entry: { id, title: `t${id}`, authorName: "a", original: false, spotify_ids: [] } });
function collector() {
  const saved = {};
  return { saved, save: (id, o) => { saved[id] = o; } };
}

test("three empty pages in a row: stop with exit 2, the three are NOT saved as errors, the rest stays untouched", async () => {
  const { saved, save } = collector();
  const asked = [];
  const answers = { 1: "ok", 2: "empty", 3: "empty", 4: "empty", 5: "ok" };
  const r = await processAll({
    ids: ["1", "2", "3", "4", "5"],
    fetch: async (id) => { asked.push(id); return answers[id] === "ok" ? ok(id) : { status: "empty", reason: "x" }; },
    save,
  });
  assert.equal(r.exitCode, EXIT_STOP);
  assert.equal(r.stop, "failures");
  assert.deepEqual(asked, ["1", "2", "3", "4"], "sound 5 must not be asked any more");
  assert.deepEqual(Object.keys(saved), ["1"]);
  assert.deepEqual(r.pendingFailures, ["2", "3", "4"]);
  assert.match(stopMessage(r), /STOP: 3 pages in a row/);
});

test("two empty pages, then success: both saved as errors, counter reset, exit 0", async () => {
  const { saved, save } = collector();
  const sequence = { 1: "empty", 2: "empty", 3: "ok", 4: "empty", 5: "empty" };
  const r = await processAll({
    ids: ["1", "2", "3", "4", "5"],
    fetch: async (id) => (sequence[id] === "ok" ? ok(id) : { status: "empty" }),
    save,
  });
  assert.equal(r.exitCode, 0);
  assert.equal(r.stop, null);
  assert.deepEqual(Object.keys(saved).sort(), ["1", "2", "3", "4", "5"]);
  assert.equal(saved["1"].error, "no_music_data");
  assert.match(saved["1"].fetched_at, /^\d{4}-\d\d-\d\dT/);
  assert.equal(saved["3"].title, "t3");
  assert.equal(r.failed, 4);
});

test("--accept-missing (maxFailures=Infinity): no stop on many empty pages", async () => {
  const { saved, save } = collector();
  const r = await processAll({ ids: ["1", "2", "3", "4"], fetch: async () => ({ status: "empty" }), save, maxFailures: Infinity });
  assert.equal(r.exitCode, 0);
  assert.equal(Object.keys(saved).length, 4);
});

test("captcha in the middle of the run: stop with exit 2, earlier ones saved, nothing asked afterwards", async () => {
  const { saved, save } = collector();
  const asked = [];
  const r = await processAll({
    ids: ["1", "2", "3"],
    fetch: async (id) => { asked.push(id); return id === "2" ? { status: "captcha" } : ok(id); },
    save,
  });
  assert.equal(r.exitCode, EXIT_STOP);
  assert.equal(r.stop, "captcha");
  assert.deepEqual(asked, ["1", "2"]);
  assert.deepEqual(Object.keys(saved), ["1"]);
  assert.match(stopMessage(r), /captcha/);
});

test("an empty page before the captcha is not saved as an error", async () => {
  const { saved, save } = collector();
  const r = await processAll({ ids: ["1", "2"], fetch: async (id) => (id === "1" ? { status: "empty" } : { status: "captcha" }), save });
  assert.equal(r.exitCode, EXIT_STOP);
  assert.deepEqual(saved, {});
});

test("three empty pages, control sound returns data: the three count as deleted, the run goes on, exit 0", async () => {
  // Real case 2026-12-06: 87 of 1,130 sounds deleted (statusCode 10219/10218/10203), 3 in a row by chance.
  const { saved, save } = collector();
  const asked = [];
  const controlled = [];
  const answers = { 1: "ok", 2: "empty", 3: "empty", 4: "empty", 5: "ok" };
  const r = await processAll({
    ids: ["1", "2", "3", "4", "5"],
    fetch: async (id) => { asked.push(id); return answers[id] === "ok" ? ok(id) : { status: "empty", reason: "x" }; },
    control: async (id) => { controlled.push(id); return ok(id); },
    save,
  });
  assert.equal(r.exitCode, 0);
  assert.equal(r.stop, null);
  assert.deepEqual(controlled, ["1"], "control with the last sound that worked");
  assert.deepEqual(asked, ["1", "2", "3", "4", "5"]);
  assert.deepEqual(Object.keys(saved).sort(), ["1", "2", "3", "4", "5"]);
  assert.equal(saved["3"].error, "no_music_data");
  assert.equal(r.failed, 3);
  assert.equal(r.controls, 1);
});

test("three empty pages, the control sound is empty too: stop like a block, nothing saved as an error", async () => {
  const { saved, save } = collector();
  const answers = { 1: "ok", 2: "empty", 3: "empty", 4: "empty", 5: "ok" };
  const r = await processAll({
    ids: ["1", "2", "3", "4", "5"],
    fetch: async (id) => (answers[id] === "ok" ? ok(id) : { status: "empty", reason: "x" }),
    control: async () => ({ status: "empty", reason: "x" }),
    save,
  });
  assert.equal(r.exitCode, EXIT_STOP);
  assert.equal(r.stop, "failures");
  assert.equal(r.controlId, "1");
  assert.deepEqual(Object.keys(saved), ["1"]);
  assert.match(stopMessage(r), /STOP: 3 pages in a row.*the sound 1, which worked before, returns none/);
});

test("control sound shows a captcha: stop because of the captcha", async () => {
  const { saved, save } = collector();
  const r = await processAll({
    ids: ["1", "2", "3", "4"],
    fetch: async (id) => (id === "1" ? ok(id) : { status: "empty" }),
    control: async () => ({ status: "captcha" }),
    save,
  });
  assert.equal(r.stop, "captcha");
  assert.equal(r.exitCode, EXIT_STOP);
  assert.deepEqual(Object.keys(saved), ["1"]);
});

test("without a known sound (series right at the start, no controlId): no control, stop as before", async () => {
  const { save } = collector();
  let controls = 0;
  const r = await processAll({
    ids: ["2", "3", "4"],
    fetch: async () => ({ status: "empty" }),
    control: async () => { controls++; return ok("x"); },
    save,
  });
  assert.equal(controls, 0);
  assert.equal(r.stop, "failures");
});

test("start value controlId (a sound from an earlier run) is used for the first control", async () => {
  const { save } = collector();
  const controlled = [];
  const r = await processAll({
    ids: ["2", "3", "4", "5"],
    fetch: async (id) => (id === "5" ? ok(id) : { status: "empty" }),
    control: async (id) => { controlled.push(id); return ok(id); },
    controlId: "99",
    save,
  });
  assert.deepEqual(controlled, ["99"]);
  assert.equal(r.exitCode, 0);
});

test("the pause is called between the sounds, not before the first", async () => {
  let pauses = 0;
  await processAll({ ids: ["1", "2", "3"], fetch: async (id) => ok(id), save: () => {}, pause: async () => { pauses++; } });
  assert.equal(pauses, 2);
});

// ---------- Resuming ----------
test("resuming: existing cache files (error entries too) are skipped, --refetch fetches everything", () => {
  const dir = tmp();
  fs.writeFileSync(path.join(dir, "1.json"), "{}");
  fs.writeFileSync(path.join(dir, "2.json"), JSON.stringify({ id: "2", error: "no_music_data" }));
  const fav = [{ music_id: "1" }, { music_id: "2" }, { music_id: "3" }];
  assert.deepEqual(pendingIds(fav, dir), ["3"]);
  assert.deepEqual(pendingIds(fav, dir, true), ["1", "2", "3"]);
});

// ---------- Sound ids end up in file names ----------
test("sound ids: only plain digits pass; others are skipped and never become a file name", () => {
  assert.deepEqual(["7123456789", "1", "1".repeat(25)].map(validId), [true, true, true]);
  assert.deepEqual(["", "1".repeat(26), "12a", "../12", "12\n", " 12", "12/../../x", "-1"].map(validId), Array(8).fill(false));
  const dir = tmp();
  const fav = [{ music_id: "../../evil" }, { music_id: "12\n" }, { music_id: 7 }, { music_id: null }];
  assert.deepEqual(pendingIds(fav, dir), ["7"]);
  assert.equal(buildEntry("9", { musicInfo: { music: { id: "../9", title: "T" } } }), null, "an id with a path in TikTok's answer is dropped");
  assert.equal(buildEntry("9", { musicInfo: { music: { id: "9\n", title: "T" } } }), null);
});

// ---------- Retry on timeout ----------
test("timeout: exactly one retry", async () => {
  let n = 0;
  const r1 = await fetchWithRetry(async () => (++n === 1 ? { status: "timeout" } : { status: "ok" }), "1");
  assert.deepEqual([r1.status, n], ["ok", 2]);
  n = 0;
  const r2 = await fetchWithRetry(async () => { n++; return { status: "timeout" }; }, "1");
  assert.deepEqual([r2.status, n], ["timeout", 2]);
  n = 0;
  const r3 = await fetchWithRetry(async () => { n++; return { status: "empty" }; }, "1");
  assert.deepEqual([r3.status, n], ["empty", 1]);
});

// ---------- Building the entry (missing metadata) ----------
test("buildEntry: tt2dsp maps to Spotify (3) and Apple (1); a missing music object gives null", () => {
  const sp = "S".repeat(22);
  const e = buildEntry("9", { musicInfo: { music: { id: "9", title: "T", authorName: "A", original: true, duration: 20, coverMedium: "c",
    tt2dsp: { tt_to_dsp_song_infos: [{ platform: 3, song_id: sp }, { platform: 1, song_id: "42" }, { platform: 3, song_id: "" }] } } } });
  assert.deepEqual([e.spotify_ids, e.apple_ids, e.original, e.cover], [[sp], ["42"], true, "c"]);
  assert.match(e.fetched_at, /^\d{4}-\d\d-\d\dT/);
  assert.equal(buildEntry("9", { statusCode: 10216 }), null);
  assert.equal(buildEntry("9", { musicInfo: {} }), null);
  assert.equal(buildEntry("9", null), null);
  const o = buildEntry("9", { musicInfo: { music: { id: "9", title: "T" } } });
  assert.equal(o.original, null, "a missing original field stays null (classify turns it into an error)");
  assert.deepEqual(o.spotify_ids, []);
});

// ---------- End to end against a local test server (no TikTok) ----------
function testServer() {
  const hits = [];
  const sp = "S".repeat(22);
  let musicPages = 0;
  const server = http.createServer((req, res) => {
    hits.push(req.url);
    const m = req.url.match(/^\/(ok|captcha|empty|mixed|block)\/music\/x-(\d+)$/);
    if (m) {
      const [, mode, id] = m;
      musicPages++;
      res.setHeader("Content-Type", "text/html; charset=utf-8");
      const captcha = mode === "captcha" ? '<div id="captcha-verify-container">Verify</div>' : "";
      // deleted: TikTok answers normally but without a music object (statusCode 10219), as observed 2026-12-06
      const deleted = (mode === "mixed" && id.startsWith("9")) || (mode === "block" && musicPages > 1);
      const call = mode === "empty" ? "" : `<script>fetch('/api/music/detail/?musicId=${id}${deleted ? "&gone=1" : ""}')</script>`;
      return res.end(`<!doctype html><title>x</title>${captcha}${call}`);
    }
    if (/^\/api\/music\/detail\/\?musicId=\d+&gone=1$/.test(req.url)) {
      res.setHeader("Content-Type", "application/json");
      return res.end(JSON.stringify({ statusCode: 10219, statusMsg: "" }));
    }
    const d = req.url.match(/^\/api\/music\/detail\/\?musicId=(\d+)$/);
    if (d) {
      res.setHeader("Content-Type", "application/json");
      return res.end(JSON.stringify({ statusCode: 0, musicInfo: { music: { id: d[1], title: `Title ${d[1]}`, authorName: "Author", original: false,
        duration: 30, playUrl: `http://127.0.0.1:${server.address().port}/clip.mp3`, tt2dsp: { tt_to_dsp_song_infos: [{ platform: 3, song_id: sp }, { platform: 1, song_id: "42" }] } } } }));
    }
    if (req.url === "/clip.mp3") { res.setHeader("Content-Type", "audio/mpeg"); return res.end(Buffer.from("ID3-test-audio")); }
    res.statusCode = 404; res.end("no");
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve({ server, hits, port: server.address().port })));
}

function run(mode, port, ids, lang = "en") {
  const data = tmp();
  fs.writeFileSync(path.join(data, "favorites.json"), JSON.stringify(ids.map((i) => ({ music_id: i, link: "x", date: "d" }))));
  const env = { ...process.env, TTS_DATA_DIR: data, TTS_TEST_FAST: "1", TTS_LANG: lang, TTS_PAGE_URL: `http://127.0.0.1:${port}/${mode}/music/x-{id}` };
  return { data, start: () => spawnAsync("node", [script], env) };
}
function spawnAsync(cmd, args, env) {
  // spawnSync would block the test server (same process); therefore asynchronous.
  return new Promise((resolve) => {
    const p = spawn(cmd, args, { env });
    let out = "", err = "";
    p.stdout.on("data", (b) => (out += b));
    p.stderr.on("data", (b) => (err += b));
    p.on("close", (code) => resolve({ code, out, err }));
  });
}

test("end to end: normal pages are saved, audio lands in <data>/audio, the second run resumes (fetches nothing)", async () => {
  const { server, hits, port } = await testServer();
  try {
    const l = run("ok", port, ["111", "222"]);
    const r = await l.start();
    assert.equal(r.code, 0, r.out + r.err);
    const e = JSON.parse(fs.readFileSync(path.join(l.data, "tiktok", "111.json"), "utf-8"));
    assert.deepEqual([e.title, e.original, e.spotify_ids, e.apple_ids], ["Title 111", false, ["S".repeat(22)], ["42"]]);
    assert.equal(e.audio_check.public, true);
    assert.equal(e.audio_check.type, "audio/mpeg");
    assert.equal(e.audio_file, "audio/111.mp3");
    assert.match(e.fetched_at, /^\d{4}-\d\d-\d\dT/);
    assert.equal(fs.readFileSync(path.join(l.data, "audio", "111.mp3"), "utf-8"), "ID3-test-audio");
    assert.match(r.out, /111: ok - Title 111/);
    const before = hits.filter((u) => u.includes("/music/x-")).length;
    const r2 = await l.start();
    assert.equal(r2.code, 0, r2.out + r2.err);
    assert.match(r2.out, /0 still to look up/);
    assert.equal(hits.filter((u) => u.includes("/music/x-")).length, before, "the second run must not fetch a page");
  } finally { server.close(); }
});

test("end to end: captcha page -> exit 2 and the stop message, nothing saved", async () => {
  const { server, hits, port } = await testServer();
  try {
    const l = run("captcha", port, ["111", "222", "333"]);
    const r = await l.start();
    assert.equal(r.code, 2, r.out + r.err);
    assert.match(r.err, /STOP: TikTok is asking for a captcha/);
    assert.equal(fs.readdirSync(path.join(l.data, "tiktok")).length, 0);
    assert.equal(hits.filter((u) => u.includes("/music/x-")).length, 1, "no further page after the captcha");
  } finally { server.close(); }
});

test("end to end with TTS_LANG=de: captcha page -> exit 2 and the German stop message", async () => {
  const { server, port } = await testServer();
  try {
    const l = run("captcha", port, ["111", "222"], "de");
    const r = await l.start();
    assert.equal(r.code, 2, r.out + r.err);
    assert.match(r.err, /STOPP: TikTok verlangt ein Captcha/);
    assert.match(r.out, /111: Captcha\/Verifizierung erkannt/);
    assert.match(r.out, /2 gespeicherte Sounds, 2 noch nachzuschlagen/);
  } finally { server.close(); }
});

test("end to end: three pages without music data in a row -> exit 2, fourth page not fetched, nothing saved as an error", async () => {
  const { server, hits, port } = await testServer();
  try {
    const l = run("empty", port, ["111", "222", "333", "444"]);
    const r = await l.start();
    assert.equal(r.code, 2, r.out + r.err);
    assert.match(r.err, /STOP: 3 pages in a row/);
    assert.equal(fs.readdirSync(path.join(l.data, "tiktok")).length, 0);
    const pages = hits.filter((u) => u.includes("/music/x-"));
    assert.equal(pages.some((u) => u.includes("444")), false);
    assert.equal(pages.length, 6, "3 sounds x (1 try + 1 retry after a timeout)");
  } finally { server.close(); }
});

test("end to end: three deleted sounds in a row (statusCode 10219), control sound works -> go on, exit 0", async () => {
  const { server, hits, port } = await testServer();
  try {
    const l = run("mixed", port, ["111", "911", "922", "933", "444"]);
    const r = await l.start();
    assert.equal(r.code, 0, r.out + r.err);
    assert.match(r.out, /Checking 111, which worked before: TikTok answers there/);
    for (const id of ["911", "922", "933"]) {
      const e = JSON.parse(fs.readFileSync(path.join(l.data, "tiktok", `${id}.json`), "utf-8"));
      assert.equal(e.error, "no_music_data");
      assert.equal(e.id, id);
    }
    assert.equal(JSON.parse(fs.readFileSync(path.join(l.data, "tiktok", "444.json"), "utf-8")).title, "Title 444");
    const pages111 = hits.filter((u) => u.endsWith("/music/x-111")).length;
    assert.equal(pages111, 2, "111 once in the run, once as the control");
    assert.equal(hits.filter((u) => u === "/clip.mp3").length, 4, "the control loads no audio (2 requests each for 111 and 444: check + file)");
  } finally { server.close(); }
});

test("end to end: after the first sound TikTok returns nothing any more, not even for the control sound -> exit 2, block message", async () => {
  const { server, port } = await testServer();
  try {
    const l = run("block", port, ["111", "222", "333", "444", "555"]);
    const r = await l.start();
    assert.equal(r.code, 2, r.out + r.err);
    assert.match(r.err, /STOP: 3 pages in a row.*the sound 111, which worked before, returns none/);
    assert.deepEqual(fs.readdirSync(path.join(l.data, "tiktok")), ["111.json"]);
  } finally { server.close(); }
});

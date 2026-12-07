// Review page, design B (one sound at a time), in a real browser (headless, muted, no network): arrows and keys,
// auto-advance to the next undecided sound, Z jumps back, Space plays the clip, the address keeps the view across a
// reload and Back/Forward, the exact list's "Leave out", the done state and the phone's group sheet.
// The decision API is a small in-memory stand-in, so decisions survive a reload like with the real server.
// Run: node --test tests/node/review_flow.test.mjs
import test, { before, after } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { launchBrowser } from "../../node/browser.mjs";
import { t } from "../../node/i18n.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");

const tiktok = (title, original = true) => ({ title, authorName: "x", original, duration: 30, audio_file: "yes", cover_file: null });
const candidate = (c, title = "Song") => ({ spotify_id: c.repeat(22), title, artists: ["B"], album: null, year: null, has_data: true });
const reason = { code: "upload_mapped", params: {} };

function buildPage(extra = [], added = []) {
  const classification = [
    { music_id: "301", category: "check", reason, tiktok: tiktok("Sound 1"), candidate: candidate("1") },
    { music_id: "302", category: "check", reason, tiktok: tiktok("Sound 2"), candidate: candidate("2") },
    { music_id: "303", category: "check", reason, tiktok: tiktok("Sound 3"), candidate: candidate("3") },
    { music_id: "304", category: "check", reason: { code: "official_title_differs", params: { tiktok_title: "Tune (Slowed)", spotify_title: "Tune" } },
      tiktok: tiktok("Tune (Slowed)", false), candidate: candidate("4", "Tune") },
    { music_id: "305", category: "exact", reason: { code: "exact_match", params: {} }, tiktok: tiktok("Exact", false), candidate: candidate("5", "Exact") },
    { music_id: "306", category: "unknown", reason: { code: "upload_no_song", params: {} }, tiktok: tiktok("original sound"), candidate: null },
    ...extra,
  ];
  const code = "import json,sys; sys.path.insert(0, sys.argv[1]); from tiktok_to_spotify import review_page; d=json.load(sys.stdin); "
    + "sys.stdout.buffer.write(review_page.build_page(d['c'], set(d['a'])).encode('utf-8'))";
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const r = spawnSync(python, ["-I", "-c", code, root], { input: JSON.stringify({ c: classification, a: added }), encoding: "utf-8" });
  assert.equal(r.status, 0, r.stderr);
  return r.stdout;
}

function silentWav(seconds = 30, rate = 8000) {
  const n = seconds * rate, b = Buffer.alloc(44 + n * 2);
  b.write("RIFF", 0); b.writeUInt32LE(36 + n * 2, 4); b.write("WAVE", 8); b.write("fmt ", 12);
  b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(rate, 24);
  b.writeUInt32LE(rate * 2, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write("data", 36); b.writeUInt32LE(n * 2, 40);
  return b;
}

const HTML = buildPage(), WAV = silentWav();
// the same plus a sound whose suggestion is already in the playlist (group "in_playlist", last in the order)
const HTML_IN_PLAYLIST = buildPage([{ music_id: "307", category: "check", reason, tiktok: tiktok("Sound 7"), candidate: candidate("7") }], ["7".repeat(22)]);
const STAND_IN = "<!doctype html><script>parent.postMessage({type:'ready'},'*')</script>";
let browser;
before(async () => { browser = await launchBrowser({ extraArgs: ["--autoplay-policy=no-user-gesture-required"] }); });
after(async () => { await browser.close(); });

// A page with its own decision store (kept across reloads). Returns the page and the list of POST bodies.
// delay: the saved decisions answer that late, with what the store held when they were asked for.
async function openPage({ store = {}, hash = "", viewport = { width: 1280, height: 900 }, html = HTML, delay = 0 } = {}) {
  const ctx = await browser.newContext({ locale: "en-US", viewport });
  const posts = [];
  await ctx.route("**/*", (r) => r.abort());  // no network
  await ctx.route("http://tts.test/", (r) => r.fulfill({ contentType: "text/html; charset=utf-8", body: html }));
  await ctx.route("http://tts.test/audio/*", (r) => r.fulfill({ contentType: "audio/wav", body: WAV }));
  await ctx.route("https://open.spotify.com/embed/**", (r) => r.fulfill({ contentType: "text/html", body: STAND_IN }));
  await ctx.route("http://tts.test/api/decisions", (r) => {
    const body = JSON.stringify(store);
    setTimeout(() => r.fulfill({ contentType: "application/json", body }).catch(() => {}), delay);
  });
  await ctx.route("http://tts.test/api/decision", (r) => {
    const body = JSON.parse(r.request().postData());
    posts.push(body);
    const entry = { action: body.action, time: "2026-12-07T10:00:00" };
    if (body.action === "add") entry.spotify_id = body.spotify_id || "x".repeat(22);
    store[body.music_id] = entry;
    return r.fulfill({ contentType: "application/json", body: JSON.stringify({ ok: true, entry }) });
  });
  const page = await ctx.newPage();
  await page.goto("http://tts.test/" + hash);
  await page.waitForFunction(() => document.querySelectorAll(".status").length > 0);
  await page.waitForTimeout(150);  // the decisions are loaded
  return { ctx, page, posts, store };
}

const shown = (page) => page.$$eval(".queue article.card", (cs) => cs.filter((c) => c.checkVisibility()).map((c) => c.dataset.id));
// the address is h and the page shows it (the sound of #group/pos, or the view of #name)
const hashIs = (page, h) => page.waitForFunction((h) => {
  if (location.hash !== h) return false;
  const m = h.match(/^#([a-z_]+)\/(\d+)$/), c = document.querySelector(".queue article.card.current");
  return m ? !!c && c.checkVisibility() && c.dataset.group === m[1] && c.dataset.pos === m[2]
    : document.body.dataset.view === h.slice(1);
}, h, { timeout: 3000 });
const text = (page, selector) => page.locator(selector).first().textContent();
const paused = (page, id) => page.$eval(`article.card[data-id="${id}"] audio`, (a) => a.paused);

test("one sound at a time: arrows, A and S, auto-advance to the next undecided one, Z jumps back, Space plays", async () => {
  const { ctx, page, posts } = await openPage();
  try {
    assert.deepEqual(await shown(page), ["301"]);
    await hashIs(page, "#recognized/1");
    assert.equal(await text(page, "#vpos"), t("page.pos_of", { pos: 1, total: 3 }, "en"));
    await page.keyboard.press("ArrowRight");
    await hashIs(page, "#recognized/2");
    assert.deepEqual(await shown(page), ["302"]);

    // A: saved, the pill shows, then the next undecided sound comes by itself
    await page.keyboard.press("a");
    await page.waitForFunction(() => document.getElementById("decided").textContent === "1");
    assert.deepEqual(posts.at(-1), { music_id: "302", action: "add", spotify_id: "2".repeat(22) });
    // (no Undo in the pill: the Undo below takes back exactly this decision)
    assert.equal(await text(page, 'article.card[data-id="302"] .status'), t("page.status_will_add", {}, "en"));
    await hashIs(page, "#recognized/3");
    assert.deepEqual(await shown(page), ["303"]);

    // back to the decided one: pill and a ring on the chosen button
    await page.keyboard.press("ArrowLeft");
    await hashIs(page, "#recognized/2");
    assert.equal(await page.isVisible('article.card[data-id="302"] .pill'), true);
    assert.equal(await page.getAttribute('article.card[data-id="302"] button[data-action=add]', "aria-pressed"), "true");
    assert.equal(await page.getAttribute('article.card[data-id="302"] button[data-action=skip]', "aria-pressed"), "false");

    // S on 301: the next undecided one is 303 (302 is passed over)
    await page.keyboard.press("ArrowLeft");
    await hashIs(page, "#recognized/1");
    await page.keyboard.press("s");
    await hashIs(page, "#recognized/3");
    assert.deepEqual(posts.at(-1), { music_id: "301", action: "skip" });

    // Z undoes the last decision and jumps back to it
    await page.keyboard.press("z");
    await hashIs(page, "#recognized/1");
    assert.deepEqual(posts.at(-1), { music_id: "301", action: "reset" });
    assert.equal(await text(page, 'article.card[data-id="301"] .status'), "");
    assert.equal(await text(page, "#decided"), "1");
    assert.equal(await page.isDisabled('article.card[data-id="301"] [data-undo-last]'), false);  // 302 can still be undone

    // the Undo button takes back this sound's decision (the last one left) without moving on
    await page.keyboard.press("ArrowRight");
    await hashIs(page, "#recognized/2");
    await page.click('article.card[data-id="302"] [data-undo-last]');
    await page.waitForFunction(() => document.getElementById("decided").textContent === "0");
    assert.deepEqual(posts.at(-1), { music_id: "302", action: "reset" });
    await page.waitForTimeout(600);
    assert.deepEqual(await shown(page), ["302"]);

    // Space plays and pauses the clip on screen; moving on stops it
    await page.keyboard.press(" ");
    await page.waitForFunction(() => !document.querySelector('article.card[data-id="302"] audio').paused);
    assert.equal(await page.getAttribute('article.card[data-id="302"] .tt-play', "aria-label"), t("page.tt_pause", {}, "en"));
    await page.keyboard.press(" ");
    await page.waitForFunction(() => document.querySelector('article.card[data-id="302"] audio').paused);
    await page.keyboard.press(" ");
    await page.waitForFunction(() => !document.querySelector('article.card[data-id="302"] audio').paused);
    await page.keyboard.press("ArrowRight");
    await hashIs(page, "#recognized/3");
    assert.equal(await paused(page, "302"), true, "The clip kept playing after moving to the next sound");

    // the last sound: "next" is disabled, previous works across groups
    await page.keyboard.press("ArrowRight");
    await hashIs(page, "#other_version/1");
    assert.equal(await page.isDisabled('[data-go="1"]'), true);
    assert.equal(await text(page, "#vtitle"), t("page.group_other_version_title", {}, "en"));
  } finally { await ctx.close(); }
});

test("the address keeps the view: a reload opens the same sound with its decision, Back and Forward work", async () => {
  const { ctx, page, store } = await openPage();
  try {
    await page.keyboard.press("ArrowRight");
    await hashIs(page, "#recognized/2");
    await page.keyboard.press("a");
    await hashIs(page, "#recognized/3");
    await page.reload();
    await page.waitForFunction(() => document.querySelectorAll(".status").length > 0);
    await hashIs(page, "#recognized/3");
    assert.deepEqual(await shown(page), ["303"]);
    await page.goBack();
    await hashIs(page, "#recognized/2");
    assert.deepEqual(await shown(page), ["302"]);
    await page.waitForFunction(() => document.querySelector('article.card[data-id="302"] .pill'));  // decision came from the server
    await page.goForward();
    await hashIs(page, "#recognized/3");
    // without an address the page opens the first undecided sound
    await page.goto("http://tts.test/");
    await page.waitForFunction(() => location.hash === "#recognized/1");
    store["301"] = { action: "skip", time: "x" };
    await page.goto("http://tts.test/");
    await page.waitForFunction(() => location.hash === "#recognized/3", null, { timeout: 3000 });
    // a sound in another group by address
    await page.goto("http://tts.test/#other_version/1");
    await page.waitForFunction(() => document.querySelectorAll(".status").length > 0);
    assert.deepEqual(await shown(page), ["304"]);
  } finally { await ctx.close(); }
});

test("the exact matches are a list: Leave out, then Add back", async () => {
  const { ctx, page, posts } = await openPage();
  try {
    await page.click('[data-tile="exact"]');
    await hashIs(page, "#exact");
    assert.equal(await page.isVisible(".row[data-id='305']"), true);
    assert.deepEqual(await shown(page), []);
    await page.click(".row[data-id='305'] button");
    await page.waitForFunction((l) => document.querySelector(".row[data-id='305'] button").textContent === l, t("page.btn_add_after_all", {}, "en"));
    assert.deepEqual(posts.at(-1), { music_id: "305", action: "skip" });
    assert.equal(await page.getAttribute(".row[data-id='305']", "class"), "row gone");
    await page.click(".row[data-id='305'] button");
    await page.waitForFunction((l) => document.querySelector(".row[data-id='305'] button").textContent === l, t("page.btn_not_this", {}, "en"));
    assert.deepEqual(posts.at(-1), { music_id: "305", action: "reset" });
  } finally { await ctx.close(); }
});

test("after the last decision the done state names the next step; finished groups get a tick", async () => {
  const store = { 301: { action: "skip", time: "x" }, 302: { action: "add", time: "x", spotify_id: "2".repeat(22) }, 303: { action: "skip", time: "x" } };
  const { ctx, page } = await openPage({ store });
  try {
    await hashIs(page, "#other_version/1");
    assert.equal(await page.isVisible('[data-group-link=recognized] .tick'), true);
    assert.equal(await page.isVisible('[data-group-link=other_version] .tick'), false);
    await page.keyboard.press("a");
    await hashIs(page, "#done");
    assert.equal(await page.isVisible('[data-view="done"]'), true);
    assert.equal(await text(page, "#vtitle"), t("page.done_heading", {}, "en"));
    assert.equal(await text(page, '[data-view="done"] .big'), t("page.done_title", {}, "en"));
    assert.match(await text(page, '[data-view="done"] code'), / add$/);
    assert.equal(await text(page, '[data-view="done"] [data-i18n="page.done_intro"]'), t("page.done_intro", {}, "en"));
    assert.equal(await text(page, 'section[data-view="done"] a.go-add'), t("web.review_add", {}, "en"));
    assert.equal(await page.getAttribute('section[data-view="done"] a.go-add', "href"), "/#add");
    assert.equal(await text(page, "#done-nosong a"), t("page.done_nosong", { count: 1 }, "en"));
    assert.equal(await page.isVisible('[data-group-link=other_version] .tick'), true);
    assert.equal(await text(page, "#decided"), "4");
    // the numbers agree: "To decide" + "No song info" = the bar's total; the heading says only the suggestions are done
    assert.equal(await text(page, "#progress .count"), t("page.progress", { n: 4, total: 5 }, "en"));
    assert.equal(await text(page, '[data-tile="queue"] b'), "4");
    assert.equal(await text(page, '[data-tile="nosong"] b'), "1");
    assert.equal(await text(page, '[data-tile="exact"] span'), t("page.exact_title", {}, "en"));
  } finally { await ctx.close(); }
});

test("a bad, unknown or stale address opens the first undecided sound; #done only when all are decided", async () => {
  const store = { 301: { action: "skip", time: "x" } };
  for (const hash of ["#bogus", "#same/2", "#done", "#%E0%A4%A"]) {
    const { ctx, page } = await openPage({ store, hash });
    try {
      await hashIs(page, "#recognized/2");
      await page.waitForSelector('article.card[data-id="301"] .pill', { state: "attached", timeout: 3000 });  // the saved ones loaded
    } finally { await ctx.close(); }
  }
  const all = { ...store, 302: { action: "skip", time: "x" }, 303: { action: "skip", time: "x" }, 304: { action: "skip", time: "x" } };
  const { ctx, page } = await openPage({ store: all, hash: "#bogus" });
  try { await hashIs(page, "#done"); } finally { await ctx.close(); }
});

test("A before the saved decisions arrive does nothing; afterwards it decides as usual", async () => {
  const { ctx, page, posts, store } = await openPage({ delay: 900 });
  try {
    await page.keyboard.press("a");  // ignored: the page does not know yet what was decided before
    await page.waitForTimeout(300);
    assert.deepEqual(posts, []);
    assert.equal(await page.$eval('article.card[data-id="301"] .status', (s) => !!s.querySelector(".pill")), false);
    await page.waitForTimeout(1000);  // the answer has arrived by now
    await page.keyboard.press("a");
    await page.waitForFunction(() => document.querySelector('article.card[data-id="301"] .pill'));
    assert.equal(store["301"].action, "add");
    await hashIs(page, "#recognized/2");
    assert.equal(await page.$eval('article.card[data-id="301"] .status', (s) => !!s.querySelector(".pill")), true);
    assert.equal(await text(page, "#decided"), "1");
  } finally { await ctx.close(); }
});

test("after a click on a slider A, S and Z still decide; the arrows move the slider", async () => {
  const { ctx, page, posts } = await openPage();
  try {
    await page.click("article.card.current .seek");
    await page.keyboard.press("ArrowRight");
    await page.waitForTimeout(200);
    await hashIs(page, "#recognized/1");
    await page.keyboard.press("a");
    await page.waitForFunction(() => document.querySelector('article.card[data-id="301"] .pill'), null, { timeout: 2000 });
    assert.deepEqual(posts.at(-1), { music_id: "301", action: "add", spotify_id: "1".repeat(22) });
    await hashIs(page, "#recognized/2");
    await page.click("#volume");
    await page.keyboard.press("z");
    await hashIs(page, "#recognized/1");
    assert.deepEqual(posts.at(-1), { music_id: "301", action: "reset" });
  } finally { await ctx.close(); }
});

test("A then S within the pause: the last choice counts and the page moves on once", async () => {
  const { ctx, page, posts, store } = await openPage();
  try {
    await page.keyboard.press("a");
    await page.keyboard.press("s");
    await hashIs(page, "#recognized/2");
    await page.waitForTimeout(700);
    await hashIs(page, "#recognized/2");
    assert.deepEqual(posts.map((p) => p.action), ["add", "skip"]);
    assert.equal(store["301"].action, "skip");
  } finally { await ctx.close(); }
});

test("the pill's Undo is hidden while the Undo button would undo this sound; older decisions keep it", async () => {
  const { ctx, page, posts } = await openPage();
  try {
    await page.keyboard.press("a");
    await page.waitForFunction(() => document.querySelector('article.card[data-id="301"] .pill'));
    assert.equal(await page.locator('article.card[data-id="301"] .pill button').count(), 0);
    await hashIs(page, "#recognized/2");
    await page.keyboard.press("s");
    await hashIs(page, "#recognized/3");
    await page.keyboard.press("ArrowLeft");
    await page.keyboard.press("ArrowLeft");
    await hashIs(page, "#recognized/1");
    await page.click('article.card[data-id="301"] .pill button');
    await page.waitForFunction(() => !document.querySelector('article.card[data-id="301"] .pill'));
    assert.deepEqual(posts.at(-1), { music_id: "301", action: "reset" });
  } finally { await ctx.close(); }
});

test("no song info: Skip on a row is saved and shows Skipped with Undo", async () => {
  const { ctx, page, posts } = await openPage({ hash: "#nosong" });
  try {
    await page.click('article.card[data-id="306"] button[data-action=skip]');
    await page.waitForFunction(() => document.querySelector('article.card[data-id="306"] .pill'));
    assert.deepEqual(posts.at(-1), { music_id: "306", action: "skip" });
    assert.equal(await text(page, 'article.card[data-id="306"] .status'), `${t("page.status_skipped", {}, "en")} · ${t("page.undo", {}, "en")}`);
    await hashIs(page, "#nosong");
  } finally { await ctx.close(); }
});

test("a sound whose suggestion is already in the playlist has no Add or Skip, and A / S do nothing there", async () => {
  const { ctx, page, posts } = await openPage({ html: HTML_IN_PLAYLIST, hash: "#in_playlist/1" });
  try {
    await hashIs(page, "#in_playlist/1");
    assert.equal(await page.locator("article.card.current button[data-action=add]:visible").count(), 0);
    assert.equal(await page.locator("article.card.current button[data-action=skip]:visible").count(), 0);
    assert.equal(await page.isVisible("article.card.current .tag"), true);
    assert.equal(await page.isVisible("article.card.current .actions [data-other]"), true);
    await page.keyboard.press("a");
    await page.keyboard.press("s");
    await page.waitForTimeout(600);
    assert.deepEqual(posts, []);
    await hashIs(page, "#in_playlist/1");
  } finally { await ctx.close(); }
});

test("from the fifth Spotify player on, the oldest goes back to its button", async () => {
  const { ctx, page } = await openPage({ html: HTML_IN_PLAYLIST });
  try {
    for (const id of ["301", "302", "303", "304", "307"]) await page.$eval(`article.card[data-id="${id}"] button.spotify-load`, (b) => b.click());
    await page.waitForTimeout(300);
    assert.equal(await page.locator(".candidate-slot iframe").count(), 4);
    assert.equal(await page.locator('article.card[data-id="301"] iframe').count(), 0);
    assert.equal(await page.locator('article.card[data-id="301"] button.spotify-load').count(), 1);
    assert.equal(await page.locator('article.card[data-id="307"] iframe').count(), 1);
  } finally { await ctx.close(); }
});

test("phone: the picker opens the groups as a sheet, the speaker button shows the volume", async () => {
  const { ctx, page } = await openPage({ viewport: { width: 390, height: 844 } });
  try {
    assert.equal(await page.isVisible("#side"), false);
    assert.equal(await text(page, "#pk-title"), t("page.group_recognized_title", {}, "en"));
    await page.click("#picker");
    assert.equal(await page.isVisible("#side"), true);
    assert.equal(await page.getAttribute("#side", "role"), "dialog");
    await page.click("[data-group-link=other_version]");
    await hashIs(page, "#other_version/1");
    assert.equal(await page.isVisible("#side"), false);
    assert.equal(await page.isVisible("#volume"), false);
    await page.click("#vol-btn");
    assert.equal(await page.isVisible("#volume"), true);
    assert.equal(await page.isVisible("article.card.current .actions button[data-action=add]"), true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  } finally { await ctx.close(); }
});

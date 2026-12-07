// Review page language in a real browser (headless, muted, no network): the page follows navigator.languages,
// the EN | DE switch changes every text including the ones the script writes later, and the choice is remembered.
// Expected texts come from the catalogs through node/i18n.mjs, so a reworded text does not break this test.
// Run: node --test tests/node/language.test.mjs
import test, { before, after } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { launchBrowser } from "../../node/browser.mjs";
import { t } from "../../node/i18n.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const SID = "5".repeat(22);
const REASON = { tiktok_title: "Tune <i>", spotify_title: "Other", tiktok_artist: "A", spotify_artists: "B" };
const SWITCH = "[data-lang-switch] button[data-lang]";

function buildPage() {
  const tiktok = { title: "Sound", authorName: "x", original: true, duration: 30, audio_file: null, cover_file: null };
  const candidate = { spotify_id: SID, title: "Song", artists: ["B"], album: null, year: null, has_data: true };
  const classification = [
    { music_id: "201", category: "exact", reason: { code: "exact_match", params: {} },
      tiktok: { ...tiktok, original: false }, candidate: { ...candidate, spotify_id: "6".repeat(22) } },
    { music_id: "202", category: "check", reason: { code: "official_both_differ", params: REASON }, tiktok, candidate },
    { music_id: "203", category: "unknown", reason: { code: "upload_no_song", params: {} }, tiktok, candidate: null },
  ];
  const code = "import json,sys; sys.path.insert(0, sys.argv[1]); from tiktok_to_spotify import review_page; "
    + "sys.stdout.buffer.write(review_page.build_page(json.load(sys.stdin), set()).encode('utf-8'))";
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const r = spawnSync(python, ["-I", "-c", code, root], { input: JSON.stringify(classification), encoding: "utf-8" });
  assert.equal(r.status, 0, r.stderr);
  return r.stdout;
}

const HTML = buildPage();
let browser;
before(async () => { browser = await launchBrowser(); });
after(async () => { await browser.close(); });

// A page in a fresh context (own localStorage) with the given browser locale. server: "up" | "down" | "rejects".
async function openPage(locale, { server = "up" } = {}) {
  const ctx = await browser.newContext({ locale, viewport: { width: 1280, height: 1800 } });
  await ctx.route("**/*", (r) => r.abort());  // no network
  await ctx.route("http://tts.test/", (r) => r.fulfill({ contentType: "text/html; charset=utf-8", body: HTML }));
  await ctx.route("http://tts.test/api/decisions", (r) => (server === "down"
    ? r.abort() : r.fulfill({ contentType: "application/json", body: "{}" })));
  await ctx.route("http://tts.test/api/decision", (r) => {
    const body = JSON.parse(r.request().postData());
    if (server === "rejects") return r.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify({ error: "boom" }) });
    return r.fulfill({ contentType: "application/json", body: JSON.stringify({ ok: true, entry: { action: body.action, time: "2026-12-06T10:00:00", spotify_id: body.spotify_id } }) });
  });
  const page = await ctx.newPage();
  await page.goto("http://tts.test/");
  await page.waitForFunction(() => document.querySelectorAll(".status").length > 0);
  return { ctx, page };
}

const text = (page, selector) => page.locator(selector).first().textContent();
const pressed = (page, lang) => page.getAttribute(`${SWITCH}[data-lang="${lang}"]`, "aria-pressed");

async function expectLanguage(page, lang) {
  assert.equal(await page.getAttribute("html", "lang"), lang);
  assert.equal(await text(page, "h1"), t("page.title", {}, lang));
  assert.equal(await text(page, "article.card .reason"), t("reason.official_both_differ", REASON, lang));
  assert.equal(await text(page, "button.spotify-load span:last-child"), t("page.spotify_play", {}, lang));
  assert.equal(await text(page, "article.card .actions button[data-action=add] [data-i18n]"), t("page.btn_add", {}, lang));
  assert.equal(await text(page, ".row button"), t("page.btn_not_this", {}, lang));
  assert.equal(await text(page, "p.muted"), t("page.intro", { count: 3 }, lang));
  assert.equal(await page.getAttribute("article.card .paste input", "placeholder"), t("page.paste_placeholder", {}, lang));
  assert.equal(await page.getAttribute(".volume", "aria-label"), t("page.volume_group", {}, lang));
  assert.equal(await text(page, "label[for=volume]"), t("page.volume_label", {}, lang));
  assert.equal(await text(page, "footer span"), t("page.footer_intro", {}, lang));
  assert.equal(await pressed(page, lang), "true");
  assert.equal(await pressed(page, lang === "de" ? "en" : "de"), "false");
  // user data is text, never translated: the title with "<i>" shows up literally
  assert.ok((await text(page, "article.card .head h3")).includes("Sound"));
}

test("a German browser gets the German page; the switch toggles to English and back and is remembered", async () => {
  const { ctx, page } = await openPage("de-DE");
  try {
    await expectLanguage(page, "de");
    await page.click(`${SWITCH}[data-lang="en"]`);
    await expectLanguage(page, "en");
    await page.reload();
    await page.waitForFunction(() => document.querySelectorAll(".status").length > 0);
    await expectLanguage(page, "en");  // remembered although the browser says German
    assert.equal(await page.evaluate(() => localStorage.getItem("tts_lang")), "en");
    await page.click(`${SWITCH}[data-lang="de"]`);
    await expectLanguage(page, "de");
    await page.reload();
    await page.waitForFunction(() => document.querySelectorAll(".status").length > 0);
    await expectLanguage(page, "de");
  } finally { await ctx.close(); }
});

test("an English browser and an unsupported one get English", async () => {
  for (const locale of ["en-US", "fr-FR"]) {
    const { ctx, page } = await openPage(locale);
    try { await expectLanguage(page, "en"); } finally { await ctx.close(); }
  }
});

test("a stored value that is no language is ignored, the browser language decides", async () => {
  const { ctx, page } = await openPage("de-DE");
  try {
    await page.evaluate(() => localStorage.setItem("tts_lang", "xx"));
    await page.reload();
    await page.waitForFunction(() => document.querySelectorAll(".status").length > 0);
    await expectLanguage(page, "de");
  } finally { await ctx.close(); }
});

test("texts the script writes later (status, undo, row button) follow the switch", async () => {
  const { ctx, page } = await openPage("de-DE");
  try {
    await page.click("article.card button[data-action=add]");
    await page.waitForFunction(() => document.getElementById("decided").textContent === "1");
    const status = "article.card .status";
    // the pill has no Undo of its own while the Undo button below would undo this very sound
    assert.equal(await text(page, status), t("page.status_will_add", {}, "de"));
    const total = Number(await page.getAttribute("#progress", "data-total"));
    assert.equal(await text(page, "#progress .count"), t("page.progress", { n: 1, total }, "de"));
    await page.click(`${SWITCH}[data-lang="en"]`);
    assert.equal(await text(page, status), t("page.status_will_add", {}, "en"));
    assert.equal(await text(page, "#progress .count"), t("page.progress", { n: 1, total }, "en"));
    assert.equal(await text(page, "#decided"), "1");
    // exact row (its own list, reached from the tile): "Leave out" -> skipped -> "Add back", in the language of the moment
    await page.click('[data-tile="exact"]');
    await page.click(".row button");
    await page.waitForFunction((label) => document.querySelector(".row button").textContent === label, t("page.btn_add_after_all", {}, "en"));
    // now the Undo button would undo the exact row, so the sound's pill gets its own Undo, in the language of the moment
    assert.equal(await text(page, status), `${t("page.status_will_add", {}, "en")} · ${t("page.undo", {}, "en")}`);
    await page.click(`${SWITCH}[data-lang="de"]`);
    assert.equal(await text(page, ".row button"), t("page.btn_add_after_all", {}, "de"));
    assert.equal(await text(page, status), `${t("page.status_will_add", {}, "de")} · ${t("page.undo", {}, "de")}`);
    // pasting something that is no Spotify link: the error text switches too (back to the sound, "Other song…" opens the field)
    await page.click('[data-group-link="recognized"]');
    await page.click("article.card.current .actions button[data-other]");
    await page.fill("article.card .paste input", "nonsense");
    await page.click("article.card button[data-action=paste]");
    assert.equal(await text(page, status), t("page.status_not_track_link", {}, "de"));
    await page.click(`${SWITCH}[data-lang="en"]`);
    assert.equal(await text(page, status), t("page.status_not_track_link", {}, "en"));
  } finally { await ctx.close(); }
});

test("the server banner and a rejected save are shown in the chosen language", async () => {
  let opened = await openPage("de-DE", { server: "down" });
  try {
    const banner = "#banner";
    assert.equal(await text(opened.page, banner), t("page.banner_server_down", {}, "de"));
    assert.equal(await opened.page.isVisible(banner), true);
    await opened.page.click(`${SWITCH}[data-lang="en"]`);
    assert.equal(await text(opened.page, banner), t("page.banner_server_down", {}, "en"));
  } finally { await opened.ctx.close(); }
  opened = await openPage("de-DE", { server: "rejects" });
  try {
    await opened.page.click("article.card button[data-action=add]");
    const status = "article.card .status";
    await opened.page.waitForFunction(() => document.querySelector("article.card .status").classList.contains("error"));
    assert.equal(await text(opened.page, status), t("page.status_not_saved", { message: "boom" }, "de"));
    await opened.page.click(`${SWITCH}[data-lang="en"]`);
    assert.equal(await text(opened.page, status), t("page.status_not_saved", { message: "boom" }, "en"));
  } finally { await opened.ctx.close(); }
});

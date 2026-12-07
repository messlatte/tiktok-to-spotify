// Review page in a real browser (muted, no network): one volume for all TikTok sounds, only one song at a time,
// Spotify players only on click (and then play at once), a hint when Spotify does not answer.
// The Spotify players are replaced by a stand-in under https://open.spotify.com/embed/… that speaks the postMessage
// protocol of the Spotify iFrame API (ready -> load_complete_ack, playback_started/playback_update, commands play/pause).
// One track answers "429 Too Many Requests" (without ready), as Spotify did on 2026-12-06.
// Run: node --test tests/node/playback.test.mjs   (or through tests/test_playback.py)
import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { launchBrowser } from "../../node/browser.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const SID = ["1", "2", "3"].map((c) => c.repeat(22));
const SID_429 = SID[2];
const SID_NEW = "4".repeat(22);

function buildPage() {
  const classification = SID.map((sid, i) => ({
    music_id: String(101 + i), category: "check", reason: { code: "upload_mapped", params: {} },
    tiktok: { title: `Sound ${i + 1}`, authorName: "x", original: true, duration: 30, audio_file: "yes", cover_file: null },
    candidate: { spotify_id: sid, title: "Song", artists: ["B"], album: null, year: null, has_data: true },
  }));
  const code = "import json,sys; sys.path.insert(0, sys.argv[1]); from tiktok_to_spotify import review_page; "
    + "sys.stdout.buffer.write(review_page.build_page(json.load(sys.stdin), set()).encode('utf-8'))";
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const r = spawnSync(python, ["-I", "-c", code, root], { input: JSON.stringify(classification), encoding: "utf-8" });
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

const STAND_IN = `<!doctype html><meta charset="utf-8"><script>
window.commands=[];let playing=false;
function report(){parent.postMessage({type:'playback_update',payload:{isPaused:!playing,isBuffering:false,duration:30000,position:0,playingURI:'spotify:track:x'}},'*')}
window.play=()=>{playing=true;parent.postMessage({type:'playback_started',payload:{playingURI:'spotify:track:x'}},'*');report();report()};
addEventListener('message',e=>{const c=e.data&&e.data.command;if(!c)return;commands.push(c);if(c==='pause'){playing=false;report()}if(c==='play')play()});
parent.postMessage({type:'ready'},'*');
</script>`;

async function waitFor(fn, text, tries = 80) {
  for (let i = 0; i < tries; i++) { if (await fn()) return; await new Promise((r) => setTimeout(r, 100)); }
  assert.fail(text);
}

test("volume for all, one song at a time, Spotify only on click, hint on 429", async () => {
  const html = buildPage(), wav = silentWav();
  const browser = await launchBrowser({ extraArgs: ["--autoplay-policy=no-user-gesture-required"] });
  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 2000 }, locale: "en-US" });
    const embedRequests = [];
    await ctx.route("**/*", (r) => r.abort());  // no network; the routes below take precedence
    await ctx.route("http://tts.test/", (r) => r.fulfill({ contentType: "text/html; charset=utf-8", body: html }));
    await ctx.route("http://tts.test/api/**", (r) => {  // like review_server: a saved decision comes back as its entry
      const b = r.request().method() === "POST" ? JSON.parse(r.request().postData()) : null;
      const entry = b && { action: b.action, ...(b.spotify_id ? { spotify_id: b.spotify_id } : {}) };
      return r.fulfill({ contentType: "application/json", body: JSON.stringify(b ? { ok: true, entry } : {}) });
    });
    await ctx.route("http://tts.test/audio/*", (r) => r.fulfill({ contentType: "audio/wav", body: wav }));
    await ctx.route("https://open.spotify.com/embed/**", (r) => {
      embedRequests.push(r.request().url());
      if (r.request().url().includes(SID_429)) return r.fulfill({ status: 429, contentType: "text/html", body: "<h1>429 Too Many Requests</h1>" });
      return r.fulfill({ contentType: "text/html", body: STAND_IN });
    });
    const page = await ctx.newPage();
    const players = () => Object.fromEntries(page.frames().filter((f) => f.url().startsWith("https://open.spotify.com/embed/track/"))
      .map((f) => [f.url().split("/track/")[1], f]));
    const commands = async (sid) => { const f = players()[sid]; return f ? f.evaluate(() => window.commands).catch(() => []) : []; };
    const volumes = () => page.$$eval("audio", (as) => as.map((a) => Math.round(a.volume * 100)));
    const paused = () => page.$$eval("audio", (as) => as.map((a) => a.paused));
    const card = (i) => `article.card[data-id="${101 + i}"]`;

    await page.goto("http://tts.test/");
    await page.waitForTimeout(500);
    assert.equal(embedRequests.length, 0, "Spotify players were already requested while the page loaded");
    assert.equal(await page.locator("button.spotify-load").count(), 3);

    // Volume: the slider applies to all, survives a reload, and a single player pulls all of them along
    assert.deepEqual(await volumes(), [100, 100, 100]);
    await page.$eval("#volume", (r) => { r.value = "30"; r.dispatchEvent(new Event("input")); });
    assert.deepEqual(await volumes(), [30, 30, 30]);
    assert.equal(await page.textContent("#volume-value"), "30 %");
    await page.reload();
    assert.deepEqual(await volumes(), [30, 30, 30]);
    assert.equal(await page.inputValue("#volume"), "30");
    await page.$eval("audio", (a) => { a.volume = 0.7; });
    await waitFor(async () => (await volumes()).every((v) => v === 70), "The volume of one player was not applied to all");
    assert.equal(await page.inputValue("#volume"), "70");

    // One song at a time: TikTok 1 -> TikTok 2 stops 1
    await page.$$eval("audio", (as) => as[0].play());
    await waitFor(async () => !(await paused())[0], "TikTok sound 1 does not start");
    await page.$$eval("audio", (as) => as[1].play());
    await waitFor(async () => JSON.stringify(await paused()) === "[true,false,true]", "TikTok sound 1 kept playing when 2 started");

    // Click on "Play Spotify preview" (card 1): the player loads, is acknowledged, gets play; TikTok 2 stops
    await page.click(`${card(0)} button.spotify-load`);
    await waitFor(async () => { const c = await commands(SID[0]); return c.includes("load_complete_ack") && c.includes("play"); },
      "The Spotify player loaded by click got no load_complete_ack/play");
    await waitFor(async () => (await paused()).every(Boolean), "A TikTok sound kept playing when a Spotify player started");
    assert.equal(await page.locator(`${card(0)} button.spotify-load`).count(), 0, "The load button is still there");

    // Spotify 2 by click -> Spotify 1 gets pause. Only one sound is on screen at a time, so the other cards are
    // clicked in the DOM: this checks the players themselves, not that moving to another sound stops them
    // (that is tests/node/review_flow.test.mjs).
    const domClick = (selector) => page.$eval(selector, (b) => b.click());
    await domClick(`${card(1)} button.spotify-load`);
    await waitFor(async () => (await commands(SID[0])).includes("pause"), "Spotify player 1 got no pause when 2 started");
    assert.ok(!(await commands(SID[1])).includes("pause"), "The Spotify player that just started was stopped itself");

    // TikTok 3 starts -> Spotify 2 gets pause
    await page.$$eval("audio", (as) => as[2].play());
    await waitFor(async () => (await commands(SID[1])).includes("pause"), "Spotify player 2 got no pause when a TikTok sound started");
    assert.equal((await paused())[2], false);

    // Pasted link (card 2): the player shows the new song but does not start by itself
    await page.$eval(`${card(1)} .paste input`, (i, v) => { i.value = v; }, `https://open.spotify.com/track/${SID_NEW}`);
    await domClick(`${card(1)} button[data-action="paste"]`);
    await waitFor(async () => (await commands(SID_NEW)).includes("load_complete_ack"), "The pasted song was not loaded");
    await page.waitForTimeout(300);
    assert.ok(!(await commands(SID_NEW)).includes("play"), "The pasted song started by itself");

    // Spotify answers 429 (card 3): after the wait the hint appears, on the others it does not
    await domClick(`${card(2)} button.spotify-load`);
    await waitFor(async () => (await page.locator(`${card(2)} .spotify-hint`).count()) === 1,
      "No hint although Spotify did not answer", 140);
    assert.match(await page.textContent(`${card(2)} .spotify-hint`), /is not answering right now/);
    assert.equal(await page.$eval(`${card(2)} iframe`, (f) => f.hidden), true, "The raw error page of the player still shows above the hint");
    assert.equal(await page.locator(".spotify-hint").count(), 1, "Hint also on players that did answer");
    assert.equal(embedRequests.length, 4, `Unexpected number of Spotify requests: ${embedRequests.length}`);
  } finally {
    await browser.close();
  }
});

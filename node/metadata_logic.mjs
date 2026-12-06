// Logic of tiktok_metadata.mjs, testable without TikTok: captcha detection, failure counter, resuming, retry.
// No stealth plugins, no signatures, no cookies of the user.
import fs from "node:fs";
import path from "node:path";
import { t } from "./i18n.mjs";

export const EXIT_STOP = 2;

// Typical verify / captcha elements (verify container and captcha iframes included).
export const CAPTCHA_SELECTOR =
  "[id*=captcha], [class*=captcha], [class*=Captcha], [id*=verify-container], iframe[src*=captcha]";

export async function captchaDetected(page) {
  return (await page.locator(CAPTCHA_SELECTOR).count()) > 0;
}

// A sound id is a run of digits. It becomes part of file names (cache, audio, cover), so nothing else may pass.
export const SOUND_ID_RE = /^\d{1,25}$/;
export const validId = (id) => SOUND_ID_RE.test(String(id));

// The answer of /api/music/detail/ -> our cache entry, or null when it holds no music object.
// The caller compares entry.id with the id it asked for and drops the answer if they differ.
export function buildEntry(id, response) {
  const info = response?.musicInfo;
  const m = info?.music;
  if (!m || typeof m !== "object" || !m.id || !validId(m.id)) return null;
  const dsp = m.tt2dsp?.tt_to_dsp_song_infos ?? [];
  const ids = (platform) => dsp.filter((i) => i.platform === platform && i.song_id).map((i) => String(i.song_id));
  return {
    id: String(m.id ?? id),
    title: m.title ?? null,
    authorName: m.authorName ?? null,
    album: m.album ?? null,
    original: typeof m.original === "boolean" ? m.original : null,
    is_commerce_music: m.is_commerce_music ?? null,
    duration: m.duration ?? null,
    playUrl: m.playUrl ?? null,
    cover: m.coverLarge || m.coverMedium || m.coverThumb || null,
    spotify_ids: ids(3), // platform 3 = Spotify
    apple_ids: ids(1), // platform 1 = Apple Music
    fetched_at: new Date().toISOString(),
  };
}

// Resuming: only ids that have no cache file yet (a file holding an "error" counts as present).
// Ids that are not plain digits (a hand-edited favorites.json) are skipped.
export function pendingIds(favorites, cacheDir, refetch = false) {
  return favorites.map((f) => String(f.music_id)).filter(validId)
    .filter((id) => refetch || !fs.existsSync(path.join(cacheDir, `${id}.json`)));
}

// Timeout: exactly one retry.
export async function fetchWithRetry(fetchOnce, id) {
  const r = await fetchOnce(id);
  if (r.status === "timeout") return fetchOnce(id);
  return r;
}

// Main loop.
//  fetch(id)      -> {status:"ok", entry} | {status:"empty", reason} | {status:"timeout", reason} | {status:"captcha"}
//  save(id, obj)
//  pause()        called between two sounds
//  control(id)    -> like fetch, for a sound that worked before (nothing saved, no audio)
//  controlId      start value for the control sound (a sound from an earlier run), otherwise the last ok sound
// Failures (empty) are only saved as {id, error, fetched_at} once a later sound works or the list ends. After
// `maxFailures` empty pages in a row the control sound is asked: if TikTok returns music data there, the empty sounds
// are deleted (observed 2026-12-06: 87 of 1,130 deleted, 3 in a row by chance) -> save them as errors and go on. If the
// control sound returns nothing either (or there is none), the series is NOT saved and the run stops: most likely
// TikTok is the cause, and the next run tries them again.
export async function processAll({ ids, fetch, save, pause = async () => {}, log = () => {}, maxFailures = 3,
                                   control = null, controlId = null }) {
  const result = { fetched: 0, failed: 0, skipped: 0, stop: null, exitCode: 0, pendingFailures: [], controls: 0, controlId: null };
  let series = [];
  let lastOkId = controlId;
  const saveSeries = () => {
    for (const id of series) {
      save(id, { id, error: "no_music_data", fetched_at: new Date().toISOString() });
      result.failed++;
    }
    series = [];
  };
  for (let i = 0; i < ids.length; i++) {
    const id = ids[i];
    if (i > 0) await pause();
    const r = await fetch(id);
    if (r.status === "captcha") {
      result.stop = "captcha";
      result.exitCode = EXIT_STOP;
      log(t("metadata.log_captcha", { id }));
      break;
    }
    if (r.status === "ok") {
      saveSeries();
      save(id, r.entry);
      lastOkId = id;
      result.fetched++;
      log(t("metadata.log_ok", { id, title: r.entry.title, author: r.entry.authorName, original: r.entry.original,
                                  spotify: r.entry.spotify_ids.join(",") || "-" }));
    } else {
      series.push(id);
      log(t("metadata.log_no_data", { id, reason: r.reason ?? t("metadata.reason_unknown"), count: series.length }));
      if (series.length >= maxFailures) {
        if (control && lastOkId) {
          await pause();
          const k = await control(lastOkId);
          if (k?.status === "ok") {
            result.controls++;
            log(t("metadata.log_control_ok", { id: lastOkId, count: series.length }));
            saveSeries();
            continue;
          }
          if (k?.status === "captcha") {
            result.stop = "captcha";
            result.exitCode = EXIT_STOP;
            log(t("metadata.log_control_captcha", { id: lastOkId }));
            break;
          }
          result.controlId = lastOkId;
          log(t("metadata.log_control_empty", { id: lastOkId, reason: k?.reason ?? t("metadata.reason_unknown") }));
        }
        result.stop = "failures";
        result.exitCode = EXIT_STOP;
        result.pendingFailures = series.slice();
        break;
      }
    }
  }
  if (!result.stop) saveSeries();
  return result;
}

export function stopMessage(result, maxFailures = 3) {
  if (result.stop === "captcha") return t("metadata.stop_captcha");
  if (result.stop === "failures") {
    const params = { count: maxFailures, ids: result.pendingFailures.join(", "), control: result.controlId };
    return t(result.controlId ? "metadata.stop_failures_control" : "metadata.stop_failures", params);
  }
  return "";
}

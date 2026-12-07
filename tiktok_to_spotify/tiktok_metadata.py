"""TikTok metadata per favorite: opens https://www.tiktok.com/music/x-<id> in a plain, muted, headless browser (fresh
context, no login, no cookies of yours, no stealth, no signatures) and reads the answer the page itself fetches from
/api/music/detail/.

Usage: python -m tiktok_to_spotify.tiktok_metadata [--refetch] [--accept-missing] [--lang en|de]
Reads <data>/favorites.json, writes <data>/tiktok/<id>.json (+ <data>/audio/<id>.mp3, <data>/cover/<id>.jpg).
Resumable (skips existing files). Exit 2 on a captcha or 3 empty pages in a row.
Environment: TTS_DATA_DIR, TTS_PAGE_URL and TTS_TEST_FAST (tests only), TTS_LANG, TTS_BROWSER_CHANNEL.

This is the Python port of node/tiktok_metadata.mjs, node/metadata_logic.mjs and node/browser.mjs (which stay as
reference). Playwright is imported only where a browser is needed, so the logic can be tested without one.
"""
import argparse
import json
import math
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import i18n
from .i18n import t
from .paths import data_dir, write_json_atomic

EXIT_STOP = 2

# Typical verify / captcha elements (verify container and captcha iframes included).
CAPTCHA_SELECTOR = ("[id*=captcha], [class*=captcha], [class*=Captcha], [id*=verify-container], "
                     "iframe[src*=captcha]")

# A sound id is a run of digits. It becomes part of file names (cache, audio, cover), so nothing else may pass.
_SOUND_ID = re.compile(r"[0-9]{1,25}")


class BrowserMissing(RuntimeError):
    """No browser could be started; the message names the one command that fixes it."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _js(value):
    """How the Node script printed a value in a log line: null, true, false."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def valid_id(id):
    return _SOUND_ID.fullmatch(str(id)) is not None


def captcha_detected(page):
    return page.locator(CAPTCHA_SELECTOR).count() > 0


def build_entry(id, response):
    """The answer of /api/music/detail/ -> our cache entry, or None when it holds no music object.
    The caller compares entry["id"] with the id it asked for and drops the answer if they differ."""
    info = response.get("musicInfo") if isinstance(response, dict) else None
    m = info.get("music") if isinstance(info, dict) else None
    if not isinstance(m, dict) or not m.get("id") or not valid_id(m["id"]):
        return None
    tt2dsp = m.get("tt2dsp")
    dsp = tt2dsp.get("tt_to_dsp_song_infos") if isinstance(tt2dsp, dict) else None
    if not isinstance(dsp, list):  # anything but a list counts as missing, as in the Node script
        dsp = []

    def ids(platform):
        return [str(i["song_id"]) for i in dsp if isinstance(i, dict) and i.get("platform") == platform
                and i.get("song_id")]

    return {
        "id": str(m["id"]),
        "title": m.get("title"),
        "authorName": m.get("authorName"),
        "album": m.get("album"),
        "original": m["original"] if isinstance(m.get("original"), bool) else None,
        "is_commerce_music": m.get("is_commerce_music"),
        "duration": m.get("duration"),
        "playUrl": m.get("playUrl"),
        "cover": m.get("coverLarge") or m.get("coverMedium") or m.get("coverThumb") or None,
        "spotify_ids": ids(3),  # platform 3 = Spotify
        "apple_ids": ids(1),  # platform 1 = Apple Music
        "fetched_at": _now(),
    }


def pending_ids(favorites, cache_dir, refetch=False):
    """Resuming: only ids that have no cache file yet (a file holding an "error" counts as present).
    Ids that are not plain digits (a hand-edited favorites.json) are skipped."""
    wanted = [str(f.get("music_id")) for f in favorites if isinstance(f, dict)]
    return [i for i in wanted if valid_id(i) and (refetch or not (Path(cache_dir) / f"{i}.json").exists())]


def fetch_with_retry(fetch_once, id):
    """Timeout: exactly one retry."""
    r = fetch_once(id)
    if r["status"] == "timeout":
        return fetch_once(id)
    return r


class Result:
    def __init__(self):
        self.fetched = 0
        self.failed = 0
        self.skipped = 0
        self.stop = None
        self.exit_code = 0
        self.pending_failures = []
        self.controls = 0
        self.control_id = None


def process_all(ids, fetch, save, pause=None, log=None, max_failures=3, control=None, control_id=None):
    """Main loop.
      fetch(id)    -> {status: "ok", entry} | {status: "empty", reason} | {status: "timeout", reason} | {status: "captcha"}
      save(id, obj)
      pause()      called between two sounds
      control(id)  -> like fetch, for a sound that worked before (nothing saved, no audio)
      control_id   start value for the control sound (a sound from an earlier run), otherwise the last ok sound
    Failures (empty) are only saved as {id, error, fetched_at} once a later sound works or the list ends. After
    `max_failures` empty pages in a row the control sound is asked: if TikTok returns music data there, the empty
    sounds are deleted (observed 2026-12-06: 87 of 1,130 deleted, 3 in a row by chance) -> save them as errors and go
    on. If the control sound returns nothing either (or there is none), the series is NOT saved and the run stops:
    most likely TikTok is the cause, and the next run tries them again."""
    pause = pause or (lambda: None)
    log = log or (lambda line: None)
    result = Result()
    series = []
    last_ok = control_id

    def save_series():
        for id in series:
            save(id, {"id": id, "error": "no_music_data", "fetched_at": _now()})
            result.failed += 1
        series.clear()

    for i, id in enumerate(ids):
        if i > 0:
            pause()
        r = fetch(id)
        if r["status"] == "captcha":
            result.stop, result.exit_code = "captcha", EXIT_STOP
            log(t("metadata.log_captcha", id=id))
            break
        if r["status"] == "ok":
            save_series()
            entry = r["entry"]
            save(id, entry)
            last_ok = id
            result.fetched += 1
            log(t("metadata.log_ok", id=id, title=_js(entry.get("title")), author=_js(entry.get("authorName")),
                  original=_js(entry.get("original")), spotify=",".join(entry.get("spotify_ids") or []) or "-"))
            continue
        series.append(id)
        log(t("metadata.log_no_data", id=id, reason=r.get("reason") or t("metadata.reason_unknown"),
              count=len(series)))
        if len(series) >= max_failures:
            if control and last_ok:
                pause()
                k = control(last_ok)
                if k and k["status"] == "ok":
                    result.controls += 1
                    log(t("metadata.log_control_ok", id=last_ok, count=len(series)))
                    save_series()
                    continue
                if k and k["status"] == "captcha":
                    result.stop, result.exit_code = "captcha", EXIT_STOP
                    log(t("metadata.log_control_captcha", id=last_ok))
                    break
                result.control_id = last_ok
                log(t("metadata.log_control_empty", id=last_ok,
                      reason=(k or {}).get("reason") or t("metadata.reason_unknown")))
            result.stop, result.exit_code = "failures", EXIT_STOP
            result.pending_failures = list(series)
            break
    if not result.stop:
        save_series()
    return result


def stop_message(result, max_failures=3):
    if result.stop == "captcha":
        return t("metadata.stop_captcha")
    if result.stop == "failures":
        key = "metadata.stop_failures_control" if result.control_id else "metadata.stop_failures"
        return t(key, count=max_failures, ids=", ".join(result.pending_failures), control=result.control_id)
    return ""


# ---------------------------------------------------------------- the browser

def browser_channels():
    """Installed Google Chrome, then Microsoft Edge, then Playwright's own Chromium (None). TTS_BROWSER_CHANNEL
    names the one to try first; "bundled" skips the installed ones."""
    wanted = os.environ.get("TTS_BROWSER_CHANNEL")
    if wanted == "bundled":
        return [None]
    return ([wanted] if wanted else ["chrome", "msedge"]) + [None]


LAUNCH_TIMEOUT_MS = 30000  # per browser try: a browser that hangs while starting gives up and the next one is tried


def install_command():
    """The command that installs Playwright's Chromium for the interpreter that runs this tool (a venv or pipx has its
    own); quoted when the path has a space."""
    python = f'"{sys.executable}"' if " " in sys.executable else sys.executable
    return f"{python} -m playwright install chromium"


def start_playwright():
    """Starts Playwright (call .stop() on the result). When its own driver does not start (a broken install, or a virus
    scanner that blocks it), raises BrowserMissing with the command that reinstalls Playwright instead of a traceback."""
    from playwright.sync_api import sync_playwright

    try:
        return sync_playwright().start()
    except Exception as e:
        python = f'"{sys.executable}"' if " " in sys.executable else sys.executable
        reason = (str(e).strip().splitlines() or [type(e).__name__])[0][:200]
        raise BrowserMissing(t("browser.driver", install=f"{python} -m pip install --force-reinstall playwright",
                               error=reason)) from e


def launch_browser(playwright, headless=True, extra_args=()):
    """A plain headless browser: muted, fresh profile, no login, no stealth. Raises BrowserMissing when none starts.
    Each try is limited to LAUNCH_TIMEOUT_MS (Playwright's own launch timeout)."""
    args = ["--mute-audio", *extra_args]
    last = None
    for channel in browser_channels():
        try:
            if channel is None:
                return playwright.chromium.launch(headless=headless, args=args, timeout=LAUNCH_TIMEOUT_MS)
            return playwright.chromium.launch(channel=channel, headless=headless, args=args,
                                              timeout=LAUNCH_TIMEOUT_MS)
        except Exception as e:  # not installed, not startable or too slow: next one
            last = e
    raise BrowserMissing(t("browser.missing", install=install_command())) from last


# ---------------------------------------------------------------- one run

class _HttpOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """urllib would also follow a redirect to ftp:; the answer of TikTok must not choose that."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_http(newurl):
            raise urllib.error.HTTPError(req.full_url, code, "redirect to a non-http URL refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_HttpOnlyRedirects)


def _is_http(url):
    return isinstance(url, str) and urllib.parse.urlsplit(url).scheme.lower() in ("http", "https")


def _http_get(url, headers=None, timeout=20, limit=None):
    """(status, content type, body or None); HTTP errors are answers, not exceptions. `limit` caps the bytes read
    (the audio check asks for 1 KiB; a server that ignores Range must not make us load the whole file). Only http and
    https: playUrl and cover come out of TikTok's answer, and file:, ftp: or a UNC-like file:////host/share/x must
    never be opened. Anything else raises ValueError before a request is made."""
    if not _is_http(url):
        raise ValueError("only http and https URLs are loaded")
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status, r.headers.get("content-type"), r.read(limit)
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("content-type"), None


class Lookup:
    def __init__(self, page, context, data, page_url, fast):
        from playwright.sync_api import Error, TimeoutError

        self.page, self.context, self.data, self.page_url, self.fast = page, context, Path(data), page_url, fast
        self.Error, self.TimeoutError = Error, TimeoutError

    def fetch_once(self, id, with_media=True):
        goto_error = None
        try:
            with self.page.expect_response(lambda r: "/api/music/detail/" in r.url,
                                           timeout=1000 if self.fast else 25000) as waiting:
                try:
                    self.page.goto(self.page_url.replace("{id}", id), wait_until="domcontentloaded", timeout=45000)
                except self.Error as e:
                    goto_error = e
            answer = waiting.value
        except self.TimeoutError:
            answer = None
        self.page.wait_for_timeout(300 if self.fast else 1500)
        if captcha_detected(self.page):
            return {"status": "captcha"}
        if answer is None:
            if goto_error is None or isinstance(goto_error, self.TimeoutError):
                return {"status": "timeout", "reason": t("metadata.reason_timeout")}
            first_line = str(goto_error).strip().split("\n")[0]
            return {"status": "empty", "reason": first_line or t("metadata.reason_not_loadable")}
        try:
            body = answer.json()
        except Exception:
            return {"status": "empty", "reason": t("metadata.reason_no_json", status=answer.status)}
        entry = build_entry(id, body)
        if not entry:
            code = body.get("statusCode", "?") if isinstance(body, dict) else "?"
            return {"status": "empty", "reason": t("metadata.reason_no_music_object", status_code=code)}
        if entry["id"] != str(id):
            return {"status": "empty", "reason": t("metadata.reason_other_id", id=entry["id"])}
        if with_media:
            self.fetch_media(entry)
        return {"status": "ok", "entry": entry}

    def fetch_media(self, e):
        """Audio check: is playUrl reachable without cookies? If not, load it through the (fresh, anonymous) browser
        context. The result is stored in the entry (audio_check); the file lands in <data>/audio/<id>.mp3 when it
        could be loaded."""
        e["audio_check"] = None
        e["audio_file"] = None
        if e["playUrl"]:
            try:
                status, ctype, _ = _http_get(e["playUrl"], {"Range": "bytes=0-1023"}, 20, limit=1024)
                e["audio_check"] = {"status": status, "type": ctype,
                                    "public": status in (200, 206) and bool(re.search("audio|video|octet", ctype or ""))}
            except Exception as err:
                e["audio_check"] = {"status": None, "type": None, "public": False, "error": str(err)}
            try:
                if not _is_http(e["playUrl"]):
                    body = None  # no file: nothing is requested, not even through the browser
                elif e["audio_check"]["public"]:
                    status, _, body = _http_get(e["playUrl"], timeout=30)
                    if body is None:
                        raise RuntimeError(t("metadata.download_http", status=status))
                else:
                    r = self.context.request.get(e["playUrl"], timeout=30000)
                    if not r.ok:
                        raise RuntimeError(t("metadata.download_http", status=r.status))
                    body = r.body()
                if body is not None:
                    (self.data / "audio").mkdir(parents=True, exist_ok=True)
                    (self.data / "audio" / f"{e['id']}.mp3").write_bytes(body)
                    e["audio_file"] = f"audio/{e['id']}.mp3"
            except Exception as err:
                e["audio_check"]["download_error"] = str(err)
        if e["cover"]:
            try:
                status, _, body = _http_get(e["cover"], timeout=20)
                if body is not None and 200 <= status < 300:
                    (self.data / "cover").mkdir(parents=True, exist_ok=True)
                    (self.data / "cover" / f"{e['id']}.jpg").write_bytes(body)
                    e["cover_file"] = f"cover/{e['id']}.jpg"
            except Exception:
                pass  # the cover is only decoration


def known_sound(favorites, cache_dir):
    """Start value for the control sound: a favorite that had music data in an earlier run."""
    for f in favorites:
        music_id = f.get("music_id") if isinstance(f, dict) else None
        if not valid_id(music_id):
            continue
        p = Path(cache_dir) / f"{music_id}.json"
        if not p.exists():
            continue
        try:
            if not json.loads(p.read_text(encoding="utf-8")).get("error"):
                return str(music_id)
        except (OSError, ValueError, AttributeError):
            pass  # broken cache file: next one
    return None


def main(argv=None):
    i18n.utf8_output()
    parser = argparse.ArgumentParser(prog="python -m tiktok_to_spotify.tiktok_metadata", allow_abbrev=False)
    parser.add_argument("--refetch", action="store_true")
    parser.add_argument("--accept-missing", action="store_true")
    parser.add_argument("--lang", choices=i18n.LANGUAGES)
    args = parser.parse_args(argv)
    if args.lang:
        i18n.set_language(args.lang)

    data = data_dir()
    cache_dir = data / "tiktok"
    # Only for tests against a local server: another page URL, short waits, no pause.
    page_url = os.environ.get("TTS_PAGE_URL") or "https://www.tiktok.com/music/x-{id}"
    fast = os.environ.get("TTS_TEST_FAST") == "1"

    def log(line):
        print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] {line}", flush=True)

    favorites_path = data / "favorites.json"
    if not favorites_path.exists():
        print(t("metadata.favorites_missing", path=favorites_path), file=sys.stderr)
        return 1
    favorites = json.loads(favorites_path.read_text(encoding="utf-8-sig"))
    for sub in ("tiktok", "audio", "cover"):
        (data / sub).mkdir(parents=True, exist_ok=True)

    ids = pending_ids(favorites, cache_dir, args.refetch)
    log(t("metadata.start", count=len(favorites), total=len(favorites), pending=len(ids),
          flag=" (--refetch)" if args.refetch else ""))
    if not ids:
        return 0

    try:
        p = start_playwright()
    except ImportError:
        print(t("cli.check_playwright_missing"), file=sys.stderr)
        return 1
    except BrowserMissing as e:
        print(e, file=sys.stderr)
        return 1
    max_failures = math.inf if args.accept_missing else 3
    try:
        try:
            browser = launch_browser(p)
        except BrowserMissing as e:
            print(e, file=sys.stderr)
            return 1
        try:
            context = browser.new_context(locale="de-DE" if i18n.language() == "de" else "en-US",
                                          viewport={"width": 1280, "height": 900})
            lookup = Lookup(context.new_page(), context, data, page_url, fast)
            result = process_all(
                ids=ids,
                fetch=lambda id: fetch_with_retry(lookup.fetch_once, id),
                control=lambda id: fetch_with_retry(lambda x: lookup.fetch_once(x, False), id),
                control_id=known_sound(favorites, cache_dir),
                save=lambda id, obj: write_json_atomic(cache_dir / f"{id}.json", obj),
                pause=lambda: time.sleep(0 if fast else 4 + random.random() * 4),
                log=log,
                max_failures=max_failures,
            )
        finally:
            browser.close()
    finally:
        p.stop()
    log(t("metadata.log_done", fetched=result.fetched, failed=result.failed, controls=result.controls))
    if result.exit_code:
        print(stop_message(result, 3), file=sys.stderr)
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())

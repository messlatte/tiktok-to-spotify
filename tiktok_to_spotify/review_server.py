"""Local server for the start page and the review page (127.0.0.1 only, standard library only).

  GET  /                    the start page (review_page.build_start_page; everything in the browser)
  GET  /review.html         <data>/review.html (also /review; without the file: back to the start page)
  GET  /audio/<id>.mp3      <data>/audio/<id>.mp3   (with range support, type from the file bytes)
  GET  /cover/<id>.jpg      <data>/cover/<id>.jpg
  GET  /api/decisions       <data>/decisions.json (or {})
  GET  /api/state           what the start page shows: target, Spotify login, run progress, review, add (App.state)
  POST /api/decision        {music_id, action: add|skip|reset, spotify_id?}
  POST /api/target          {save_to: liked|playlist|show, playlist_name?}   -> SAVE_TO in the settings file
  POST /api/client-id       {client_id}                                      -> SPOTIFY_CLIENT_ID in the settings file
  POST /api/connect         starts the Spotify login in a background thread and returns the address to open
  POST /api/upload          the TikTok export as the raw body (.zip or .json), name in X-TTS-Filename; starts the run
  POST /api/run             {accept_missing?}: runs the steps again on the stored upload (continues where it stopped)
  POST /api/add/preview     what would be added (the songs, the count, the target); for "show" the list with links
  POST /api/add             {ids, target, playlist_key}: adds exactly these songs (the list the user said yes to) in the
                            background; playlist_key from the preview, so a playlist chosen since is never written

Security: the server listens on 127.0.0.1 only and answers only requests whose Host is 127.0.0.1:<port> or
localhost:<port> (against DNS rebinding). Every POST also needs an Origin header of this server and the header
X-TTS-Token with the random token made at start; the server puts the token into the pages it sends (a <meta>
placeholder), the files on disk never contain it. The pages can't be framed. No answer contains a Spotify token; the
Client ID only masked. Uploads land only in <data>/upload/ under a fixed name.

Decisions are written atomically (temp file + replace) with a timestamp. "Not this one" on an exact match is
simply "skip".

Usage: python -m tiktok_to_spotify.review_server [--port 8765]
"""
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import cli, i18n, pipeline, review_page, setup_wizard, spotify_add, spotify_pages
from .i18n import t
from .paths import ROOT, data_dir, read_json, write_json_atomic

HOST, PORT = "127.0.0.1", 8765
SERVER_NAME = "tiktok-to-spotify"  # the launcher recognises "our" server by this Server: header
PID_HEADER = "X-Review-Server-Pid"
TOKEN_HEADER = "X-TTS-Token"
TOKEN_PLACEHOLDER = review_page.TOKEN_PLACEHOLDER  # in the pages as built; the token goes only into what is sent
ACTIONS = ("add", "skip", "reset")
ID_RE = re.compile(r"^[0-9]{1,25}$")  # use with fullmatch; ASCII digits only
SPOTIFY_ID_RE = re.compile(r"^[0-9A-Za-z]{22}$")  # use with fullmatch only (otherwise "...\n" matches too)
MAX_BODY = 10_000          # JSON bodies
MAX_ADD_BODY = 1_000_000   # POST /api/add carries the ids of the songs (about 26 bytes each)
UPLOAD_MAX = 100 * 1024 * 1024  # the TikTok export; real ones are a few MB
UPLOAD_NAME = "tiktok-export"   # <data>/upload/tiktok-export.zip or .json; the sender's file name is never used
RUN_MARKER = "run-state.json"   # <data>/run-state.json: how the last run from the start page ended, for a restart
REQUEST_TIMEOUT = 60            # seconds a connection may stay silent (Handler.timeout)
SPOTIFY_SETTINGS = ("api_url", "accounts_url", "redirect_port", "login_timeout_s")
_write_lock = threading.Lock()


def audio_type(head: bytes) -> str:
    if head[4:8] == b"ftyp":
        return "audio/mp4"
    if head[:3] == b"ID3" or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    return "application/octet-stream"


def upload_kind(name, head: bytes):
    """".zip" or ".json" if the file name ends that way AND the first bytes fit (a ZIP header; a JSON object or
    array after an optional byte order mark and spaces); None otherwise."""
    suffix = os.path.splitext(name.replace("\\", "/").rsplit("/", 1)[-1])[1].lower()
    if suffix == ".zip" and head[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return ".zip"
    if suffix == ".json" and head.removeprefix(b"\xef\xbb\xbf").lstrip()[:1] in (b"{", b"["):
        return ".json"
    return None


def mask(client_id):
    return ("…" + client_id[-4:]) if client_id else None


def error(key, status=400, **params):
    """An answer the page shows in its own language (key) with the server's text as the fallback."""
    return status, {"error": t(key, **params), "key": key}


def decide(data: Path, body):
    """Validate the request and write the decision. Returns (status, response object)."""
    if not isinstance(body, dict):
        return 400, {"error": t("server.body_not_object")}
    music_id, action, spotify_id = body.get("music_id"), body.get("action"), body.get("spotify_id")
    if action not in ACTIONS:
        return 400, {"error": t("server.bad_action", allowed=", ".join(ACTIONS))}
    if not isinstance(music_id, str) or not ID_RE.fullmatch(music_id):
        return 400, {"error": t("server.bad_music_id")}
    if action == "add":
        if spotify_id is None:  # take the candidate from the classification
            for item in read_json(data / "classification.json", []):
                if item["music_id"] == music_id and item.get("candidate"):
                    spotify_id = item["candidate"]["spotify_id"]
        if not isinstance(spotify_id, str) or not SPOTIFY_ID_RE.fullmatch(spotify_id):
            return 400, {"error": t("server.bad_spotify_id")}
    else:
        spotify_id = None
    entry = {"action": action, "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if spotify_id:
        entry["spotify_id"] = spotify_id
    with _write_lock:
        everything = read_json(data / "decisions.json", {})
        everything[music_id] = entry
        write_json_atomic(data / "decisions.json", everything)
    return 200, {"ok": True, "entry": entry}


def _safe(fn, default=None):
    try:
        return fn()
    except (OSError, ValueError, spotify_add.SpotifyError):
        return default


def _playlist_key(sp):
    """The playlist as this client will pick it, without asking Spotify: the stored id (none before the first add,
    and none after a new name in step 1) and the name from step 1. The preview hands it out, /api/add compares it:
    a rename in Spotify keeps the key, another choice in step 1 (also one changed and changed back) does not."""
    return f"{sp.stored_playlist_id() or ''}|{sp.playlist_name}"


class App:
    """What the start page drives: the settings, the Spotify login, the run over the export and the add. Each of the
    three background jobs runs at most once at a time. spotify: Spotify(...) parameters for tests (api_url,
    accounts_url, redirect_port, login_timeout_s); production uses Spotify's addresses and port 8766."""

    def __init__(self, data: Path, spotify=None):
        self.data = Path(data)
        self.spotify = {k: v for k, v in (spotify or {}).items() if k in SPOTIFY_SETTINGS}
        self.lock = threading.Lock()
        self.page_lock = threading.Lock()
        self.upload_lock = threading.Lock()  # one upload is written at a time
        self.login = {"state": "idle", "error": None, "hint_403": False}
        self.login_url = None  # only /api/connect returns it, never /api/state
        self.run = {"state": None, "step": None, "code": None, "message": None}
        self.add = {"state": "idle"}

    # -- helpers
    def client(self, save_to, **extra):
        return spotify_add.Spotify(self.data, save_to=save_to, output=lambda text: None, **{**self.spotify, **extra})

    def uploads(self):
        """The stored uploads, newest first."""
        found = [p for p in (self.data / "upload" / (UPLOAD_NAME + s) for s in (".zip", ".json")) if p.is_file()]
        return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)

    def rebuild_review_page(self):
        """The review page's texts name where the songs go, and its group "already there" follows added.json."""
        if (self.data / "classification.json").is_file():
            with self.page_lock:
                _safe(review_page.write_page)

    # -- what the start page shows
    def state(self):
        entry = _safe(lambda: spotify_add.env_entry(spotify_add.env_file(), "SAVE_TO"))
        target, target_error = None, None
        if entry is not None:
            try:
                target = spotify_add.read_save_to()
            except spotify_add.SpotifyError as e:
                target_error = str(e)
        record = _safe(lambda: read_json(self.data / "playlist.json"), {}) or {}
        name = record.get("name") if isinstance(record, dict) and isinstance(record.get("name"), str) else None
        client_id = _safe(spotify_add.read_client_id)
        connected = scopes_ok = False
        if target != spotify_add.SHOW:
            sp = _safe(lambda: self.client(target or spotify_add.LIKED))
            if sp is not None:
                connected, scopes_ok = sp.logged_in(), sp.has_scopes()
        used_env, _, used_data, _ = cli.places()
        return {
            "target": target, "target_error": target_error,
            "playlist": name or spotify_add.default_playlist_name(),
            "spotify": {"client_id": mask(client_id), "connected": connected, "scopes_ok": scopes_ok,
                        "env_override": bool(os.environ.get("SPOTIFY_CLIENT_ID")), "login": self.login["state"],
                        "error": self.login["error"], "hint_403": self.login["hint_403"]},
            "run": self.run_state(), "review": self.review_state(), "add": dict(self.add),
            "places": {"settings": str(used_env), "data": str(used_data)},
            "redirect_uri": setup_wizard.redirect_uri(self.spotify.get("redirect_port", spotify_add.REDIRECT_PORT)),
            "dashboard": setup_wizard.DASHBOARD, "upload_max": UPLOAD_MAX,
        }

    def run_state(self):
        """Progress from the files the steps write, never from their output: total = favorites.json; TikTok done =
        the favorites with a <data>/tiktok/<id>.json; Spotify = the songs the Spotify step looks up (the same list it
        uses) and those with a <data>/spotify/<id>.json. The step is its index in pipeline.steps()."""
        run = dict(self.run)
        favorites = _safe(lambda: read_json(self.data / "favorites.json"))
        ids = {str(f.get("music_id")) for f in favorites if isinstance(f, dict)} if isinstance(favorites, list) else set()
        tiktok = self.data / "tiktok"
        run["favorites"] = len(favorites) if isinstance(favorites, list) else None
        run["tiktok_done"] = sum(1 for p in tiktok.glob("*.json") if p.stem in ids) if tiktok.is_dir() else 0
        songs = _safe(lambda: spotify_pages.collect_ids(self.data), []) if tiktok.is_dir() else []
        run["spotify_total"] = len(songs)
        run["spotify_done"] = sum(1 for s in songs if (self.data / "spotify" / f"{s}.json").is_file())
        run["step_keys"] = list(pipeline.STEP_KEYS)
        run["upload"] = bool(self.uploads())
        run["log"] = str(self.data / "run-log.txt")
        if run["state"] is None:  # nothing ran since the server started: what the files say
            classification, marker_path = self.data / "classification.json", self.data / RUN_MARKER
            marker = _safe(lambda: read_json(marker_path))
            ended = marker.get("state") if isinstance(marker, dict) else None
            newer_result = classification.is_file() and _safe(
                lambda: classification.stat().st_mtime > marker_path.stat().st_mtime, False)
            # every run rewrites favorites.json first (in the terminal too, where no marker is written): newer than
            # classification.json means the last run has not finished
            unfinished = _safe(lambda: (self.data / "favorites.json").stat().st_mtime
                               > classification.stat().st_mtime, False)
            if ended in ("running", "stopped", "failed") and not newer_result:
                # a run that stopped, failed or was cut off when the server ended: it can be continued; an older
                # classification.json belongs to an earlier export. A run finished later (also in the terminal)
                # writes a newer classification.json.
                run.update(state="failed" if ended == "failed" else "stopped", code=marker.get("code"),
                           step=marker.get("step"), message=marker.get("message"))
                run["cut_off"] = ended == "running"  # the tool ended mid-run, not TikTok: no reason to wait
            elif classification.is_file() and not unfinished:
                run["state"] = "done"
            elif run["favorites"] is not None:
                run["state"] = "incomplete"
            else:
                run["state"] = "idle"
        return run

    def review_state(self):
        classification = _safe(lambda: read_json(self.data / "classification.json"))
        if not isinstance(classification, list):
            return {"exists": False}
        counts = cli.counts(classification)
        decisions = _safe(lambda: read_json(self.data / "decisions.json", {}), {}) or {}
        open_ids = {e.get("music_id") for e in classification if e.get("category") in ("check", "unknown")}
        decided = sum(1 for k, v in decisions.items() if k in open_ids and isinstance(v, dict)
                      and v.get("action") in ("add", "skip"))
        return {"exists": (self.data / "review.html").is_file(), "counts": counts, "decided": decided,
                "to_decide": len(open_ids)}

    # -- settings
    def set_target(self, body):
        save_to = body.get("save_to") if isinstance(body, dict) else None
        if save_to not in spotify_add.TARGETS:
            return error("web.bad_target")
        name = None
        if save_to == spotify_add.PLAYLIST:
            raw = body.get("playlist_name")
            name = spotify_add._clean(raw).strip()[:100] if isinstance(raw, str) else ""
            if not name:
                return error("web.playlist_name_missing")
        setup_wizard.write_env_value(spotify_add.env_file(), "SAVE_TO", save_to)
        if name is not None:
            setup_wizard.remember_playlist_name(name)
        self.rebuild_review_page()
        return 200, {"ok": True}

    def set_client_id(self, body):
        value = body.get("client_id") if isinstance(body, dict) else None
        if not isinstance(value, str) or not setup_wizard.valid_client_id(value):
            return error("web.client_id_invalid")
        setup_wizard.write_client_id(spotify_add.env_file(), value)
        return 200, {"ok": True, "client_id": mask(value.strip())}

    # -- the Spotify login
    def connect(self):
        """Starts the PKCE login in a background thread: its callback server waits there (port 8766 in production)
        while this answers with the authorize address, which the page opens. /api/state reports the result."""
        try:
            target = spotify_add.read_save_to()
        except spotify_add.SpotifyError as e:
            return 400, {"error": str(e)}
        if target == spotify_add.SHOW:
            return error("web.connect_show")
        try:
            client_id = spotify_add.read_client_id()
        except spotify_add.SpotifyError:
            return error("web.client_id_missing")
        with self.lock:
            if self.login["state"] == "waiting":
                if self.login_url:  # the same login still waits for Spotify: open the same page again
                    return 200, {"url": self.login_url}
                return error("web.busy", 409)
            self.login = {"state": "waiting", "error": None, "hint_403": False}
            self.login_url = None
        ready, opened = threading.Event(), {}

        def opener(url):
            opened["url"] = self.login_url = url
            ready.set()
            return True

        def work():
            try:
                sp = self.client(target, client_id=client_id, open_browser=opener)
                sp.login()
                if target == spotify_add.LIKED:  # the same test as the setup's step 5
                    sp.request("GET", "/me")
                else:
                    sp.request("GET", "/me/playlists", {"limit": 1})
                self.login = {"state": "done", "error": None, "hint_403": False}
            except spotify_add.SpotifyError as e:
                self.login = {"state": "failed", "error": str(e), "hint_403": e.status == 403}
            except Exception as e:  # never a traceback, never a token: only the kind of error
                self.login = {"state": "failed", "error": type(e).__name__, "hint_403": False}
            finally:
                self.login_url = None
                ready.set()

        threading.Thread(target=work, name="spotify-login", daemon=True).start()
        ready.wait(15)
        if opened.get("url"):
            return 200, {"url": opened["url"]}
        return 409, {"error": self.login.get("error") or t("web.busy")}

    # -- the run over the export
    def start_run(self, export, accept_missing=False):
        """Runs cli.check_prerequisites() and the steps of pipeline.steps() in a plain background thread (Playwright's
        sync API must not run in a thread with an asyncio loop). False if a run is going on already."""
        with self.lock:
            if self.run["state"] == "running":
                return False
            self.run = {"state": "running", "step": None, "code": None, "message": None}
        threading.Thread(target=self._run, args=(Path(export), accept_missing), name="run", daemon=True).start()
        return True

    def _set_run(self, **changes):
        """Changes how the run stands: first in <data>/run-state.json (so a restarted server still offers to continue
        it), then in memory, so whoever sees a state in /api/state finds the same one on disk."""
        run = {**self.run, **changes}
        _safe(lambda: write_json_atomic(self.data / RUN_MARKER, {k: run.get(k) for k in
                                                                 ("state", "step", "code", "message")}))
        self.run = run

    def _run(self, export, accept_missing):
        def finish(state, **extra):
            self._set_run(state=state, **extra)

        self._set_run()
        try:
            lines = []
            if not cli.check_prerequisites(with_browser=True, out=lines.append):
                return finish("failed", message="\n".join(str(x) for x in lines))
            log = self.data / "run-log.txt"
            log.parent.mkdir(parents=True, exist_ok=True)
            env = cli._env()
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            for number, (_, command) in enumerate(pipeline.steps(export, accept_missing=accept_missing)):
                self._set_run(step=number)
                with open(log, "ab") as out:  # the steps' output, for the curious; progress never comes from it
                    code = subprocess.run(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                          stderr=subprocess.STDOUT, creationflags=flags).returncode
                if code:
                    return finish("stopped" if code == 2 else "failed", code=code)
            self.rebuild_review_page()  # the last step built it; this one names the target chosen meanwhile
            finish("done")
        except Exception as e:  # noqa: BLE001 - the page shows it instead of a thread dying silently
            finish("failed", message=f"{type(e).__name__}: {e}"[:300])

    def resume(self, body):
        uploads = self.uploads()
        if not uploads:
            return error("web.no_upload")
        accept = bool(body.get("accept_missing")) if isinstance(body, dict) else False
        if not self.start_run(uploads[0], accept_missing=accept):
            return error("web.busy", 409)
        return 200, {"ok": True}

    # -- adding
    def preview(self):
        """What `add` shows before it asks: the songs, the count and the target. For "show" the list with links
        (no Client ID, no login, no request)."""
        try:
            target = spotify_add.read_save_to()
        except spotify_add.SpotifyError as e:
            return 400, {"error": str(e)}
        classification = _safe(lambda: read_json(self.data / "classification.json"))
        if not isinstance(classification, list):
            return error("web.no_classification")
        if target == spotify_add.SHOW:
            decisions = _safe(lambda: read_json(self.data / "decisions.json", {}), {}) or {}
            tracks, _ = spotify_add.choose_tracks(classification, decisions)
            songs = [{k: x[k] for k in ("title", "spotify_title", "artists", "spotify_id")}
                     | {"url": f"https://open.spotify.com/track/{x['spotify_id']}"} for x in tracks]
            return 200, {"target": target, "count": len(songs), "songs": songs}
        sp = self.client(target)
        if not sp.logged_in() or not sp.has_scopes():
            return error("web.not_connected")
        key = _playlist_key(sp)  # before the dry run below swaps in the playlist's real name from Spotify
        summary = {}
        try:
            spotify_add.run(self.data, apply=False, maximum=None, sp=sp, hint=False, summary=summary)
        except spotify_add.SpotifyError as e:
            return 502, {"error": str(e)}
        return 200, {"target": target, "playlist": sp.playlist_name, "playlist_key": key,
                     "count": summary.get("new", 0),
                     "songs": summary.get("songs", []), "ids": summary.get("ids", []),
                     "present": summary.get("present", 0)}

    def start_add(self, body):
        ids = body.get("ids") if isinstance(body, dict) else None
        target = body.get("target") if isinstance(body, dict) else None
        if target not in (spotify_add.LIKED, spotify_add.PLAYLIST):
            return error("web.bad_target")
        if not isinstance(ids, list) or not ids or not all(isinstance(s, str) and SPOTIFY_ID_RE.fullmatch(s)
                                                           for s in ids):
            return error("web.bad_ids")
        sp = _safe(lambda: self.client(target))
        if target == spotify_add.PLAYLIST:
            # the yes is for the playlist the list named: if another one was chosen since (second tab, step 1), ask
            # again. The same client adds below, so the playlist checked here is the one that gets written.
            shown = body.get("playlist_key")
            if not isinstance(shown, str) or sp is None or shown != _playlist_key(sp):
                return error("web.list_changed", 409)
        with self.lock:
            if self.add.get("state") == "running":
                return error("web.busy", 409)
            self.add = {"state": "running", "target": target, "total": len(ids), "done": 0}
        threading.Thread(target=self._add, args=(set(ids), target, sp), name="add", daemon=True).start()
        return 200, {"ok": True}

    def _add(self, ids, target, sp=None):
        """Adds exactly the songs the user said yes to, into exactly the target the question named (like
        `add` after its question). Progress: songs Spotify has accepted so far."""
        done = []
        try:
            sp = sp or self.client(target)
            add_tracks = sp.add_tracks

            def counted(playlist_id, tracks, on_success=None):
                def success(part):
                    if on_success:
                        on_success(part)
                    done.extend(part)
                    self.add = {**self.add, "done": len(done)}
                return add_tracks(playlist_id, tracks, on_success=success)
            sp.add_tracks = counted
            summary = {}
            spotify_add.run(self.data, apply=True, maximum=None, sp=sp, hint=False, summary=summary, only=ids)
            self.add = {**self.add, "state": "done", "added": summary.get("added", 0),
                        "present": summary.get("present", 0), "rejected": summary.get("rejected", 0),
                        "public": bool(summary.get("public")), "playlist": sp.playlist_name}
        except spotify_add.SpotifyError as e:
            self.add = {**self.add, "state": "failed", "error": str(e), "added": len(done)}
        except Exception as e:  # noqa: BLE001
            self.add = {**self.add, "state": "failed", "error": type(e).__name__, "added": len(done)}
        self.rebuild_review_page()

    # -- the upload
    def receive_upload(self, handler):
        """The raw body into <data>/upload/tiktok-export.<zip|json>; checked before anything is written: the
        length (UPLOAD_MAX, never read further), the ending of the sender's name and the first bytes. Not extracted
        (export_reader reads the ZIP in memory). Then the run starts."""
        try:
            length = int(handler.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > UPLOAD_MAX:
            return error("web.upload_too_large", 413, mb=UPLOAD_MAX // (1024 * 1024))
        if length <= 0:
            return error("web.upload_empty")
        name = urllib.parse.unquote(handler.headers.get("X-TTS-Filename") or "")
        head = handler.rfile.read(min(length, 65536))
        left = length - len(head)

        def refuse(answer):
            # read the rest (at most UPLOAD_MAX) before answering: a browser that is still sending would otherwise see
            # a broken connection instead of the reason
            nonlocal left
            while left > 0:
                chunk = handler.rfile.read(min(left, 1 << 20))
                if not chunk:
                    break
                left -= len(chunk)
            return answer

        kind = upload_kind(name, head)
        if kind is None:
            return refuse(error("web.upload_type", how=t("cli.export_how")))
        if self.run["state"] == "running" or not self.upload_lock.acquire(blocking=False):
            return refuse(error("web.busy", 409))
        try:
            folder = self.data / "upload"
            folder.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=folder, prefix=UPLOAD_NAME + ".", suffix=".part")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(head)
                    while left > 0:
                        chunk = handler.rfile.read(min(left, 1 << 20))
                        if not chunk:
                            raise OSError("upload ended early")
                        f.write(chunk)
                        left -= len(chunk)
                target = folder / (UPLOAD_NAME + kind)
                os.replace(tmp, target)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)  # our own half-written temp file
                raise
            if not self.start_run(target):
                return error("web.busy", 409)
            return 200, {"ok": True, "size": length}
        finally:
            self.upload_lock.release()


def build_handler(data: Path, port: int, token=None, spotify=None):
    """token: the secret every POST must send (a new random one if None); spotify: see App."""
    page = data / "review.html"  # = paths.page_path() for the data dir in use
    allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    # against DNS rebinding: foreign names that point to 127.0.0.1
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    token = token or secrets.token_urlsafe(32)
    app = App(data, spotify)
    start_page = []  # built on the first request (the review page module is only needed then)

    class Handler(BaseHTTPRequestHandler):
        server_version = SERVER_NAME
        # seconds a connection may stay silent: a client that stops sending in the middle of an upload must not hold
        # the upload lock for ever (a browser closes the connection; another program might not)
        timeout = REQUEST_TIMEOUT

        def end_headers(self):
            # PID_HEADER: `--stop` only stops the process that answers on the port and names itself here.
            self.send_header(PID_HEADER, str(os.getpid()))
            # the page must not be framed by other sites (clickjacking)
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            super().end_headers()

        def log_message(self, fmt, *args):
            if os.environ.get("TTS_QUIET") or self.path.startswith("/api/state"):  # the page asks every second
                return
            sys.stderr.write("[review] " + fmt % args + "\n")

        def _json(self, status, obj):
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _html(self, text):
            """A page with the token put in (only the first placeholder: the one in <head>, before any user data)."""
            raw = text.replace(TOKEN_PLACEHOLDER, token, 1).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _file(self, path: Path, content_type=None):
            if not path.is_file():
                return self._json(404, {"error": t("server.not_found")})
            size = path.stat().st_size
            start, end, status = 0, size - 1, 200
            m = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", self.headers.get("Range", ""))
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                status = 206
            with open(path, "rb") as f:
                head = f.read(16)
                f.seek(start)
                raw = f.read(end - start + 1)
            self.send_response(status)
            self.send_header("Content-Type", content_type or audio_type(head))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(raw)))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            self.wfile.write(raw)

        def _foreign_host(self):
            if self.headers.get("Host") in allowed_hosts:
                return False
            self._json(403, {"error": t("server.foreign_host")})
            return True

        def do_GET(self):
            if self._foreign_host():
                return
            path = self.path.split("?")[0]
            if path == "/":
                if not start_page:
                    start_page.append(review_page.build_start_page(i18n.language()))
                return self._html(start_page[0])
            if path in ("/review.html", "/review"):
                if not page.is_file():  # no run yet: the start page says what to do
                    self.send_response(303)
                    self.send_header("Location", "/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                return self._html(page.read_text(encoding="utf-8"))
            if path == "/favicon.ico":  # browsers ask on every page; no icon, and no 404 in their console
                self.send_response(204)
                self.end_headers()
                return
            if path == "/api/decisions":
                return self._json(200, read_json(data / "decisions.json", {}))
            if path == "/api/state":
                return self._json(200, app.state())
            m = re.fullmatch(r"/audio/([0-9]{1,25})\.mp3", path)
            if m:
                return self._file(data / "audio" / f"{m.group(1)}.mp3")
            m = re.fullmatch(r"/cover/([0-9]{1,25})\.jpg", path)
            if m:
                return self._file(data / "cover" / f"{m.group(1)}.jpg", "image/jpeg")
            return self._json(404, {"error": t("server.not_found")})

        def _allowed_post(self, drain=False):
            """Host (checked before), then Origin, then the token: a foreign page in the browser has neither the
            right Origin nor the token (it can't read our pages), and a program without Origin is refused too.
            drain: read an upload's body (at most UPLOAD_MAX) before the 403, so a tab with an old token gets the
            reason ("reload the page") instead of a broken connection."""
            if self.headers.get("Origin") not in allowed_origins:
                answer = {"error": t("server.foreign_origin")}
            elif not hmac.compare_digest((self.headers.get(TOKEN_HEADER) or "").encode("utf-8"),
                                         token.encode("ascii")):
                answer = {"error": t("web.bad_token")}
            else:
                return True
            if drain:
                self._discard_body(UPLOAD_MAX)
            self._json(403, answer)
            return False

        def _discard_body(self, limit):
            try:
                left = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return
            if left > limit:
                return
            while left > 0:
                chunk = self.rfile.read(min(left, 1 << 20))
                if not chunk:
                    return
                left -= len(chunk)

        def _body(self, limit):
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return 400, {"error": t("server.content_type")}
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length <= 0 or length > limit:
                return 400, {"error": t("server.body_missing")}
            try:
                return None, json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return 400, {"error": t("server.body_invalid")}

        def do_POST(self):
            if self._foreign_host():
                return
            path = self.path.split("?")[0]
            routes = {"/api/decision": lambda b: decide(data, b), "/api/target": app.set_target,
                      "/api/client-id": app.set_client_id, "/api/connect": lambda b: app.connect(),
                      "/api/run": app.resume, "/api/add/preview": lambda b: app.preview(), "/api/add": app.start_add}
            if path not in routes and path != "/api/upload":
                return self._json(404, {"error": t("server.not_found")})
            if not self._allowed_post(drain=path == "/api/upload"):
                return
            if path == "/api/upload":
                return self._json(*app.receive_upload(self))
            status, body = self._body(MAX_ADD_BODY if path == "/api/add" else MAX_BODY)
            if status:
                return self._json(status, body)
            return self._json(*routes[path](body))

    Handler.token = token
    Handler.app = app
    return Handler


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # otherwise the port is shared with a foreign process that already holds it


def create_server(host=HOST, port=PORT, spotify=None):
    """spotify: Spotify(...) parameters (api_url, accounts_url, redirect_port, login_timeout_s), only for tests:
    login and add then run in this process against them. Never read from the environment or a file."""
    handler = build_handler(data_dir(), port, spotify=spotify)
    server = Server((host, port), handler)
    server.token, server.app = handler.token, handler.app
    return server


def main(argv):
    i18n.utf8_output()  # titles in the log; the launcher sends stdout to a file, which would be cp1252 on Windows
    port = int(argv[argv.index("--port") + 1]) if "--port" in argv else PORT
    try:
        server = create_server(HOST, port)
    except OSError as e:
        print(t("server.port_busy", port=port, error=type(e).__name__), file=sys.stderr)
        return 1
    pid_file = data_dir() / "review-server.pid"
    # The launcher writes the pid of the process it started; behind a virtualenv's python.exe that can be a
    # redirector, so the server writes its own pid as soon as the port is bound (what `--stop` must kill).
    try:
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        pid_file.write_text(str(os.getpid()), encoding="ascii")
    except OSError:
        pass
    print(t("server.listening", host=HOST, port=port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n" + t("server.stopped"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

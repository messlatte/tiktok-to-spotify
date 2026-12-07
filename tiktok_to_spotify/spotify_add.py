"""Adds the right songs to your Liked Songs or a Spotify playlist, or only lists them (standard library only).

Where the songs go is SAVE_TO in your settings file (env_file() says which; the setup asks): liked (also when the key is missing), playlist or show.
--playlist NAME means playlist for that run. show writes nothing and needs neither a Client ID nor a login.

The default is a dry run: it shows what would be added and writes nothing. Only --apply writes.

  python -m tiktok_to_spotify.spotify_add                  dry run
  python -m tiktok_to_spotify.spotify_add --apply          really add
  python -m tiktok_to_spotify.spotify_add --apply --max 1
  python -m tiktok_to_spotify.spotify_add --login          only log in (browser)
(`tiktok-to-spotify add` calls this and asks before it writes.)

Which songs (data/classification.json + data/decisions.json; per music_id the newest decision counts):
- exact: added unless the decision is "skip".
- check / unknown: only on "add" (spotify_id from the decision, else the candidate's).
- unavailable: never.
- "reset" means: no decision.
What the tool once added successfully is kept in data/added.json together with the playlist it went into ("liked"
for Liked Songs). It is never added to that target again, even if you remove the song there later; a different
playlist (--playlist) gets it.

Spotify Web API (2026, after the February migration): GET/POST /me/playlists, GET/POST /playlists/{id}/items,
PUT /me/library and GET /me/library/contains (Liked Songs; see Spotify._library).
Login: OAuth authorization code with PKCE, no client secret. SPOTIFY_CLIENT_ID comes from the environment or the settings file.
The token is stored outside the repository (paths.user_state_dir()), so it can't end up in a commit. It carries only
the scopes of the target (playlist or library). Tokens, client ID and state never appear in output, log or error
messages; the login address is never printed.
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from . import i18n
from .i18n import set_language, t, utf8_output
from .paths import checkout_dir, data_dir, read_json, user_state_dir, write_json_atomic

API_URL = "https://api.spotify.com/v1"
ACCOUNTS_URL = "https://accounts.spotify.com"
REDIRECT_PORT = 8766
SCOPES = "playlist-read-private playlist-modify-private playlist-modify-public"
LIBRARY_SCOPES = "user-library-read user-library-modify"
LIKED, PLAYLIST, SHOW = "liked", "playlist", "show"  # SAVE_TO in the settings file; "liked" is also the target id in added.json
TARGETS = (LIKED, PLAYLIST, SHOW)
BATCH = 100          # POST /playlists/{id}/items: at most 100 songs per request
LIBRARY_BATCH = 40   # PUT /me/library and GET /me/library/contains: at most 40 URIs per request
PAGE_ITEMS = 50      # GET /playlists/{id}/items: limit at most 50
PAGE_PLAYLISTS = 50  # GET /me/playlists: limit at most 50
MAX_TRIES_429 = 3
MAX_RETRY_AFTER = 300
SPOTIFY_ID_RE = re.compile(r"^[0-9A-Za-z]{22}$")  # use with fullmatch only (otherwise "…\n" passes too)
CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
COMMAND = i18n.COMMAND


class SpotifyError(Exception):
    """Error with a translated message; the message never contains a token or a code. status: HTTP status if known."""

    def __init__(self, text="", status=None):
        super().__init__(text)
        self.status = status


def _clean(text):
    """Remove control characters (C0/C1) from titles before printing; tab and line breaks become a space."""
    return CONTROL_CHARS_RE.sub(lambda m: " " if m.group() in "\t\n\r" else "", str(text))


def default_playlist_name():
    return t("spotify.default_playlist_name")


def scopes_for(target):
    return LIBRARY_SCOPES if target == LIKED else SCOPES


# ---------------------------------------------------------------- choosing the songs

def _time(entry):
    try:
        return datetime.strptime(str(entry.get("time")), "%Y-%m-%dT%H:%M:%S%z").timestamp()
    except (ValueError, TypeError):
        return float("-inf")


def latest_decision(value):
    """Per music_id the newest decision (by "time") counts. The server writes one object per id; a list of entries
    is understood too; on equal times the later one wins. "reset" = no decision."""
    entries = [e for e in (value if isinstance(value, list) else [value]) if isinstance(e, dict)]
    newest = None
    for e in entries:
        if newest is None or _time(e) >= _time(newest):
            newest = e
    if newest is None or newest.get("action") not in ("add", "skip"):
        return None
    return newest


def choose_tracks(classification, decisions, messages=None):
    """Returns (tracks, skipped). tracks: list {music_id, title, spotify_id, category}, without duplicate Spotify
    ids; skipped: counter per reason. messages (optional list) gets one sentence per invalid id."""
    skipped = {"not_chosen": 0, "unavailable": 0, "invalid_id": 0, "duplicate_in_run": 0}
    tracks, seen = [], set()
    for e in classification:
        category = e.get("category")
        decision = latest_decision((decisions or {}).get(e["music_id"]))
        action = (decision or {}).get("action")
        if category == "unavailable":
            skipped["unavailable"] += 1
            continue
        if category == "exact":
            take = action != "skip"
        elif category in ("check", "unknown"):
            take = action == "add"
        else:
            take = False
        if not take:
            skipped["not_chosen"] += 1
            continue
        name = _clean((e.get("tiktok") or {}).get("title") or (e.get("candidate") or {}).get("title") or e["music_id"])
        sid = (decision or {}).get("spotify_id") or (e.get("candidate") or {}).get("spotify_id")
        if not isinstance(sid, str) or not SPOTIFY_ID_RE.fullmatch(sid):
            skipped["invalid_id"] += 1
            if messages is not None:
                messages.append(t("spotify.skipped_invalid_id", title=name))
            continue
        if sid in seen:
            skipped["duplicate_in_run"] += 1
            continue
        seen.add(sid)
        candidate = e.get("candidate") or {}
        same = candidate.get("spotify_id") == sid  # a pasted song: its Spotify title and artists are not known here
        artists = [a for a in candidate.get("artists") or [] if isinstance(a, str)] if same else []
        tracks.append({"music_id": e["music_id"], "title": name, "spotify_id": sid, "category": category,
                       "spotify_title": _clean(candidate.get("title") or "") if same else "",
                       "artists": _clean(", ".join(artists))})
    return tracks, skipped


# ---------------------------------------------------------------- login (PKCE)

def pkce_pair():
    """(verifier, challenge) after RFC 7636, method S256."""
    verifier = secrets.token_urlsafe(64)  # 86 characters from [A-Za-z0-9_-]
    return verifier, pkce_challenge(verifier)


def pkce_challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def env_file():
    """The one settings file, for reading and for writing: TTS_ENV_FILE if set (always, even if it doesn't exist);
    else <user folder>/settings.env if it exists; else <checkout>/.env if this is a checkout and it exists; else
    <user folder>/settings.env (made on the first write, from settings_template.txt)."""
    if os.environ.get("TTS_ENV_FILE"):
        return Path(os.environ["TTS_ENV_FILE"])
    own = user_state_dir() / "settings.env"
    if own.is_file():
        return own
    checkout = checkout_dir()
    if checkout and (checkout / ".env").is_file():
        return checkout / ".env"
    return own


def env_line_re(key):
    """A KEY= line the way people write .env files: any case, spaces around "=", an optional "export " prefix. The
    setup replaces the line this matches, so reading and writing agree."""
    return re.compile(r"\s*(?:export\s+)?" + re.escape(key) + r"\s*=(.*)", re.IGNORECASE)


def env_entry(path, key):
    """(line number, value) of the first KEY= line of a .env file, or None if there is none. The value is stripped
    and unquoted; it may be empty. A byte order mark at the start is ignored."""
    path = Path(path)
    if not path.is_file():
        return None
    pattern = env_line_re(key)
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        m = pattern.fullmatch(line)
        if m:
            return number, m.group(1).strip().strip("\"'").strip()
    return None


def env_value(path, key):
    """The value of the first KEY= line, or None if there is none or it is empty."""
    entry = env_entry(path, key)
    return (entry[1] or None) if entry else None


def client_id_in_file(path):
    return env_value(path, "SPOTIFY_CLIENT_ID")


def read_save_to():
    """Where the songs go: SAVE_TO in the settings file (liked, playlist or show). Only a missing line means liked: a line that is
    there but empty or unknown stops with a message naming the line, so a typo never sends songs somewhere the user
    didn't choose."""
    entry = env_entry(env_file(), "SAVE_TO")
    if entry is None:
        return LIKED
    value = entry[1].lower()
    if value not in TARGETS:
        raise SpotifyError(t("spotify.save_to_invalid", line=entry[0], value=_clean(entry[1])[:40],
                             path=env_file().name, command=COMMAND))
    return value


def save_to_or_default():
    """read_save_to for the review page, which only shows texts: there an invalid value counts as liked (`add` and
    `status` show the error instead)."""
    try:
        return read_save_to()
    except SpotifyError:
        return LIKED


def read_client_id():
    """The environment variable wins over the settings file, here and in the setup's test login."""
    value = os.environ.get("SPOTIFY_CLIENT_ID") or client_id_in_file(env_file())
    if not value:
        raise SpotifyError(t("spotify.client_id_missing", command=COMMAND, path=env_file()))
    return value


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # never pass Authorization on to another target
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def wait_for_callback(server, state, timeout_s):
    """Waits for GET /callback on the local server. Returns the code; wrong state or error -> SpotifyError."""
    end = time.time() + timeout_s
    server.timeout = 0.5
    server.result = None
    server.expected_state = state
    server.foreign = 0
    while server.result is None and time.time() < end:
        server.handle_request()
    if server.result is None:
        extra = t("spotify.login_foreign_ignored", count=server.foreign) if server.foreign else ""
        raise SpotifyError(t("spotify.login_timeout", seconds=int(timeout_s), extra=extra, command=COMMAND))
    result = server.result
    if not hmac.compare_digest(str(result.get("state") or ""), state):  # second guard, the handler checks already
        raise SpotifyError(t("spotify.login_state_mismatch"))
    if result.get("error"):
        error = result["error"] if re.fullmatch(r"[a-z_]{1,40}", result["error"]) else "unknown"
        raise SpotifyError(t("spotify.login_not_confirmed", error=error))
    if not result.get("code"):
        raise SpotifyError(t("spotify.login_no_code"))
    return result["code"]


def _html(text):
    page = f"<!doctype html><meta charset=utf-8><title>{COMMAND}</title><p>{text}</p>"
    return page.encode("utf-8")


def _callback_server(port):
    class Handler(BaseHTTPRequestHandler):
        timeout = 5  # hard limit per connection: an empty connection doesn't block the server

        def log_message(self, *a):
            pass

        def _send(self, status, body):
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            if url.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
            expected = getattr(self.server, "expected_state", None)
            if expected is not None and not hmac.compare_digest(str(q.get("state") or ""), expected):
                self.server.foreign = getattr(self.server, "foreign", 0) + 1
                return self._send(400, _html(t("spotify.callback_invalid")))
            self.server.result = q
            ok = bool(q.get("code")) and not q.get("error")
            self._send(200 if ok else 400, _html(t("spotify.callback_ok" if ok else "spotify.callback_failed")))

    class _Exclusive(HTTPServer):
        allow_reuse_address = False  # never share the port with someone else's SO_REUSEADDR socket

    try:
        server = _Exclusive(("127.0.0.1", port), Handler)
    except OSError:
        raise SpotifyError(t("spotify.callback_port_busy", port=port)) from None
    server.result = None
    return server


# ---------------------------------------------------------------- where the token lives

def token_path(data):
    """Token file. For the default data folders (<user folder>/data and <checkout>/data) it lives in the per-user
    folder itself, outside the data and the repository, so it can't be committed or shared by accident. Other data
    folders (tests, TTS_DATA_DIR) keep it in the data folder."""
    defaults = [user_state_dir() / "data"]
    if checkout_dir():
        defaults.append(checkout_dir() / "data")
    if Path(data).resolve() in [d.resolve() for d in defaults]:
        return user_state_dir() / "spotify_token.json"
    return Path(data) / "spotify_token.json"


# ---------------------------------------------------------------- API client

class Spotify:
    def __init__(self, data, client_id=None, api_url=None, accounts_url=None, redirect_port=REDIRECT_PORT,
                 open_browser=None, sleep=None, login_timeout_s=300, output=None, token_file=None,
                 playlist_name=None, save_to=None):
        self.data = Path(data)
        self.save_to = save_to or read_save_to()  # liked, playlist or show; decides the login's scopes too
        self.client_id = client_id
        self.api_url = (api_url or API_URL).rstrip("/")  # only as a parameter (tests), never from environment or files
        self.accounts_url = (accounts_url or ACCOUNTS_URL).rstrip("/")
        self.redirect_port = redirect_port
        self.open_browser = open_browser or webbrowser.open
        self.sleep = sleep or time.sleep
        self.login_timeout_s = login_timeout_s
        self.output = output or print
        self.token_file = Path(token_file) if token_file else token_path(self.data)
        self.log_file = self.data / "spotify-log.jsonl"
        self.playlist_name = playlist_name or default_playlist_name()
        self.name_given = bool(playlist_name)
        if not self.name_given:  # without --playlist the playlist used last is the target: name it everywhere
            stored_name = self._stored_record().get("name")
            if isinstance(stored_name, str) and stored_name.strip():
                self.playlist_name = stored_name
        self.new_is_public = False
        # "show" needs no login: its token file is never read (a broken one must not stop the list)
        self.token = None if self.save_to == SHOW else read_json(self.token_file)

    # -- helpers
    def logged_in(self):
        return bool(self.token and self.token.get("refresh_token"))

    def has_scopes(self):
        """False if the stored login lacks a scope this target needs (it was made for the other target). A token
        without a "scope" field is given the benefit of the doubt."""
        granted = (self.token or {}).get("scope")
        if not isinstance(granted, str):
            return True
        return set(scopes_for(self.save_to).split()) <= set(granted.split())

    def _secrets(self):
        return [v for k, v in (self.token or {}).items()
                if k in ("access_token", "refresh_token") and isinstance(v, str) and v]

    def scrub(self, text):
        """Mask tokens first, then shorten (a token reaching past character 200 is masked too)."""
        text = str(text)
        for secret in self._secrets():
            text = text.replace(secret, "***")
        return text[:200]

    def _log(self, method, path, status, count):
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        line = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "method": method, "path": path,
                "status": status, "count": count}
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

    def _http(self, method, url, path, headers, body=None):
        """One HTTP request. Returns (status, headers, parsed body); raises only on network errors."""
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with _OPENER.open(req, timeout=30) as r:
                status, header, raw = r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            status, header, raw = e.code, e.headers, e.read()
        except (urllib.error.URLError, OSError) as e:
            self._log(method, path, 0, None)
            raise SpotifyError(t("spotify.no_connection", host=urllib.parse.urlsplit(url).netloc,
                                 kind=type(e).__name__)) from None
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else None
        except (ValueError, UnicodeDecodeError):
            parsed = None
        return status, header, parsed

    # -- token
    def _save_token(self, answer, old=None):
        refresh = answer.get("refresh_token") or (old or {}).get("refresh_token")
        self.token = {"access_token": answer["access_token"], "refresh_token": refresh,
                      "expires_at": time.time() + int(answer.get("expires_in") or 3600) - 60,
                      # a refresh answer may leave the scope out: then the login's scope still holds
                      "scope": answer.get("scope") or (old or {}).get("scope") or scopes_for(self.save_to)}
        write_json_atomic(self.token_file, self.token)

    def _token_request(self, fields):
        body = urllib.parse.urlencode(fields).encode("ascii")
        status, _, answer = self._http("POST", self.accounts_url + "/api/token", "/api/token",
                                       {"Content-Type": "application/x-www-form-urlencoded"}, body)
        self._log("POST", "/api/token", status, None)
        if status != 200 or not isinstance(answer, dict) or not answer.get("access_token"):
            code = answer.get("error") if isinstance(answer, dict) else None
            code = code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,40}", code) else "unknown"
            raise SpotifyError(t("spotify.token_refused", status=status, error=code))
        return answer

    def refresh(self):
        if not self.logged_in():
            raise SpotifyError(t("spotify.not_logged_in", command=COMMAND))
        try:
            answer = self._token_request({"grant_type": "refresh_token", "refresh_token": self.token["refresh_token"],
                                          "client_id": self.client_id or read_client_id()})
        except SpotifyError as e:
            raise SpotifyError(t("spotify.refresh_failed", reason=str(e), command=COMMAND)) from None
        self._save_token(answer, self.token)

    def login(self):
        client_id = self.client_id or read_client_id()
        self.client_id = client_id
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(24)
        server = _callback_server(self.redirect_port)
        try:
            redirect = f"http://127.0.0.1:{server.server_address[1]}/callback"
            url = self.accounts_url + "/authorize?" + urllib.parse.urlencode({
                "client_id": client_id, "response_type": "code", "redirect_uri": redirect,
                "code_challenge_method": "S256", "code_challenge": challenge, "state": state,
                "scope": scopes_for(self.save_to)})
            self.output(t("spotify.browser_opening"))
            if self.open_browser(url) is False:
                raise SpotifyError(t("spotify.browser_failed"))
            code = wait_for_callback(server, state, self.login_timeout_s)
        finally:
            server.server_close()
        answer = self._token_request({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
                                      "client_id": client_id, "code_verifier": verifier})
        self._save_token(answer)
        self.output(t("spotify.logged_in"))

    def _access(self):
        if not self.logged_in():
            self.login()
        elif (self.token.get("expires_at") or 0) <= time.time():
            self.refresh()
        return self.token["access_token"]

    # -- calls
    def request(self, method, path, query=None, body=None):
        """One API request, retried on 429 (Retry-After, at most 3 tries) and renewed once on 401."""
        url = self.api_url + path + ("?" + urllib.parse.urlencode(query) if query else "")
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        renewed, tries_429 = False, 0
        while True:
            headers = {"Authorization": "Bearer " + self._access(), "Accept": "application/json"}
            if payload is not None:
                headers["Content-Type"] = "application/json"
            status, header, answer = self._http(method, url, path, headers, payload)
            if isinstance(answer, dict):
                n = len(answer["items"]) if isinstance(answer.get("items"), list) else None
            else:
                n = None
            if body and isinstance(body.get("uris"), list):
                n = len(body["uris"])
            elif query and isinstance(query.get("uris"), str):
                n = len(query["uris"].split(","))
            self._log(method, path, status, n)
            if 200 <= status < 300:
                return answer
            if status == 401:
                if renewed:
                    raise SpotifyError(t("spotify.unauthorized_twice", command=COMMAND))
                renewed = True
                self.refresh()
                continue
            if status == 429:
                tries_429 += 1
                try:
                    wait = max(1, int(header.get("Retry-After") or 1))
                except (TypeError, ValueError):
                    wait = 1
                if tries_429 >= MAX_TRIES_429:
                    raise SpotifyError(t("spotify.rate_limited_giving_up", tries=MAX_TRIES_429))
                if wait > MAX_RETRY_AFTER:
                    raise SpotifyError(t("spotify.rate_limited_long", seconds=wait))
                self.output(t("spotify.rate_limited_waiting", seconds=wait))
                self.sleep(wait)
                continue
            message = ""
            if isinstance(answer, dict) and isinstance(answer.get("error"), dict):
                message = ": " + self.scrub(answer["error"].get("message") or "")
            raise SpotifyError(t("spotify.http_error", method=method, path=path, status=status, message=message),
                               status=status)

    # -- playlist
    def _stored_record(self):
        try:
            record = read_json(self.data / "playlist.json")
        except (ValueError, OSError):
            record = None
        return record if isinstance(record, dict) else {}

    def stored_playlist_id(self):
        """The id in playlist.json if this run targets it: without --playlist, or when --playlist names it."""
        record = self._stored_record()
        pid = record.get("id")
        if isinstance(pid, str) and pid and (not self.name_given or record.get("name") == self.playlist_name):
            return pid
        return None

    def find_playlist(self):
        """Looks for the playlist (stored id, else name + own owner) in GET /me/playlists, page by page.

        The stored id (playlist.json) counts only when no name was asked for, or the asked-for name is the stored
        one: `--playlist Other` must never write into the playlist of an earlier run. Without --playlist the stored
        playlist wins even if its name differs (renamed in Spotify, or the default name of the other language), and
        playlist_name takes its real name so the question and the summary name the playlist that gets written. With
        --playlist the stored playlist also has to still carry that name in Spotify."""
        stored = self.stored_playlist_id()
        by_name, offset = [], 0
        while True:
            page = self.request("GET", "/me/playlists", {"limit": PAGE_PLAYLISTS, "offset": offset}) or {}
            items = page.get("items") or []
            for p in items:
                if not isinstance(p, dict):
                    continue
                if (stored and p.get("id") == stored and not p.get("collaborative")
                        and (not self.name_given or p.get("name") == self.playlist_name)):
                    if not self.name_given and isinstance(p.get("name"), str) and p["name"]:
                        self.playlist_name = p["name"]
                    return stored
                if p.get("name") == self.playlist_name:
                    by_name.append(p)
            offset += len(items)
            if not page.get("next") or not items:
                break
        if by_name:
            me = (self.request("GET", "/me") or {}).get("id")
            own = [p for p in by_name if me and (p.get("owner") or {}).get("id") == me]
            shared = [p for p in own if p.get("collaborative")]
            usable = [p for p in own if not p.get("collaborative")]
            if shared:
                self.output(t("spotify.collaborative_ignored", count=len(shared), name=self.playlist_name))
            if len(usable) > 1:
                self.output(t("spotify.several_own", count=len(usable), name=self.playlist_name))
            if usable:
                return usable[0]["id"]
        return None

    def create_playlist(self):
        answer = self.request("POST", "/me/playlists", body={
            "name": self.playlist_name, "public": False, "description": t("spotify.playlist_description")}) or {}
        if not answer.get("id"):
            raise SpotifyError(t("spotify.created_without_id"))
        # Spotify often ignores "public": false on creation (observed 2026-12-06: public=True came back, and a PUT
        # with public=false answered 200 and changed nothing). The API can't fix it; only the Spotify app can.
        self.new_is_public = answer.get("public") is True
        return answer["id"]

    def existing_ids(self, playlist_id):
        ids, offset = set(), 0
        while True:
            page = self.request("GET", f"/playlists/{playlist_id}/items",
                                {"limit": PAGE_ITEMS, "offset": offset}) or {}
            items = page.get("items") or []
            for e in items:
                it = (e or {}).get("item") or (e or {}).get("track") or {}  # "item" is new, "track" deprecated
                sid = it.get("id")
                if not sid and str(it.get("uri") or "").startswith("spotify:track:"):
                    sid = it["uri"].rsplit(":", 1)[1]
                if sid:
                    ids.add(sid)
            offset += len(items)
            if not page.get("next") or not items:
                break
        return ids

    # -- Liked Songs
    def _library(self, method, path, ids):
        """One /me/library request with Spotify URIs (PUT /me/library saves, GET /me/library/contains checks; at most
        LIBRARY_BATCH). The API reference (save-library-items, check-library-contains) documents `uris` as a
        comma-separated query parameter, which is what this sends; the code sample in Spotify's February 2026
        migration guide sends it as a JSON body instead. Checked against the real API on 2026-12-07 (PUT, contains,
        DELETE with uris as a query parameter)."""
        return self.request(method, path, {"uris": ",".join(f"spotify:track:{s}" for s in ids)})

    def liked_ids(self, ids):
        """The ids among `ids` that are in the user's Liked Songs (GET /me/library/contains, 40 per request)."""
        ids, found = list(dict.fromkeys(ids)), set()
        for i in range(0, len(ids), LIBRARY_BATCH):
            part = ids[i:i + LIBRARY_BATCH]
            answer = self._library("GET", "/me/library/contains", part)
            if not isinstance(answer, list) or len(answer) != len(part):
                raise SpotifyError(t("spotify.contains_unexpected"))
            found |= {s for s, yes in zip(part, answer) if yes is True}
        return found

    def _post(self, playlist_id, tracks):
        if playlist_id == LIKED:
            self._library("PUT", "/me/library", [x["spotify_id"] for x in tracks])
            return
        self.request("POST", f"/playlists/{playlist_id}/items",
                     body={"uris": [f"spotify:track:{x['spotify_id']}" for x in tracks]})

    def add_tracks(self, playlist_id, tracks, on_success=None):
        """tracks: list {spotify_id, ...}, sent in batches of BATCH (LIBRARY_BATCH for playlist_id LIKED). If Spotify
        answers a batch with 400, its songs are tried one by one; one that gets 400 again is "rejected". Returns
        (added, rejected) as lists. on_success(list) is called after every successful request. Any other error
        stops; the message names how far it got."""
        added, rejected = [], []
        size = LIBRARY_BATCH if playlist_id == LIKED else BATCH

        def attempt(part):
            self._post(playlist_id, part)
            added.extend(part)
            if on_success:
                on_success(part)

        try:
            for i in range(0, len(tracks), size):
                batch = tracks[i:i + size]
                try:
                    attempt(batch)
                except SpotifyError as e:
                    if e.status != 400:
                        raise
                    if len(batch) == 1:  # a single one: retrying would not help
                        rejected.extend(batch)
                        continue
                    for x in batch:
                        try:
                            attempt([x])
                        except SpotifyError as e2:
                            if e2.status != 400:
                                raise
                            rejected.append(x)
        except SpotifyError as e:
            raise SpotifyError(t("spotify.so_far", message=str(e), count=len(added)), status=e.status) from None
        return added, rejected


# ---------------------------------------------------------------- the run

def _show(tracks):
    for x in tracks:
        print(f"  {x['title']} → {x['spotify_id']}")


def added_to(added, spotify_id, playlist_id):
    """True if an earlier run added the song to this playlist (or to Liked Songs: playlist_id LIKED). Entries
    without "playlists" (written before the playlist was recorded, always into a playlist) count for every playlist
    but not for Liked Songs; with playlist_id None only those count."""
    entry = added.get(spotify_id)
    if entry is None:
        return False
    lists = entry.get("playlists") if isinstance(entry, dict) else None
    if not isinstance(lists, list):
        return playlist_id != LIKED
    return playlist_id is not None and playlist_id in lists


def _shell_arg(text):
    """An argument the way the user types it in the shell the command line names (cmd/PowerShell or sh); None if
    no quoting keeps it intact in both cmd and PowerShell ($ ` " % ! or a trailing backslash)."""
    if COMMAND.endswith(".cmd"):
        if re.search(r'[$`"%!]', text) or text.endswith("\\"):
            return None
        return f'"{text}"'
    return shlex.quote(text)


def read_added(data):
    """data/added.json: {spotify_id: {"time", "music_id", "playlists": [ids]}}. Missing file: empty. Broken: stop, because without it
    something you removed would be added again."""
    path = Path(data) / "added.json"
    try:
        value = read_json(path, {})
    except (ValueError, OSError):
        value = None
    if not isinstance(value, dict):
        raise SpotifyError(t("spotify.added_file_unreadable", path=path.name))
    return value


def run(data, apply, maximum, login_only=False, sp=None, hint=True, summary=None, only=None, **settings):
    """One run. summary (optional dict) gets {"new": n, "playlist": name, "ids": [...]} so the caller can ask before
    applying; only (a set of Spotify ids) then limits the apply to exactly the songs the user said yes to."""
    data = Path(data)
    sp = sp or Spotify(data, **settings)
    if sp.save_to == SHOW:
        if login_only:
            print(t("spotify.show_no_login", command=COMMAND))
            return 0
        return show(data, summary)
    if login_only:
        sp.login()
        return 0
    if sp.logged_in() and not sp.has_scopes():  # never a request with a login made for the other target
        raise SpotifyError(t(f"spotify.scope_missing_{sp.save_to}", command=COMMAND))
    liked = sp.save_to == LIKED

    def k(key):  # the text that names the target: "..._liked" for Liked Songs
        return key + "_liked" if liked else key
    classification = read_json(data / "classification.json")
    if classification is None:
        raise SpotifyError(t("spotify.classification_missing", command=COMMAND))
    decisions = read_json(data / "decisions.json", {})
    added = read_added(data)
    messages = []
    tracks, skipped = choose_tracks(classification, decisions, messages)
    n_skipped = sum(skipped.values())
    print(t("spotify.header_apply" if apply else "spotify.header_dry"))
    print(t("spotify.selected", count=len(tracks), skipped=n_skipped, not_chosen=skipped["not_chosen"],
            unavailable=skipped["unavailable"], invalid=skipped["invalid_id"],
            duplicate=skipped["duplicate_in_run"]))
    for m in messages:
        print(m)

    playlist_id, present_ids, checked = None, set(), False
    if apply and not tracks:
        print(t("spotify.nothing_to_add"))
        print(t(k("spotify.summary"), added=0, present=0, skipped=n_skipped, extra=""))
        return 0
    if apply or sp.logged_in():
        if liked:
            playlist_id = LIKED
            present_ids = sp.liked_ids([x["spotify_id"] for x in tracks])
        else:
            playlist_id = sp.find_playlist()
            if playlist_id:
                present_ids = sp.existing_ids(playlist_id)
            elif apply and any(not added_to(added, x["spotify_id"], None) for x in tracks):  # never an empty playlist
                playlist_id = sp.create_playlist()
                print(t("spotify.created", name=sp.playlist_name))
                if sp.new_is_public:
                    print(t("spotify.created_public"))
        checked = True
        if playlist_id and apply and not liked:  # a dry run (also one with --playlist) never changes the next target
            write_json_atomic(data / "playlist.json", {"id": playlist_id, "name": sp.playlist_name})
    else:
        print(t(k("spotify.not_logged_in_dry")))
    if not apply and sp.logged_in() and not playlist_id:
        print(t("spotify.playlist_missing_dry", name=sp.playlist_name))

    # the playlist the songs go to; unknown without a login: then only entries without "playlists" count as added
    # before, so the dry run shows an upper bound and the apply (which checks the playlist) never adds more
    target = playlist_id if checked else (LIKED if liked else None)
    present = [x for x in tracks if x["spotify_id"] in present_ids]
    earlier = [x for x in tracks if x["spotify_id"] not in present_ids and added_to(added, x["spotify_id"], target)]
    new = [x for x in tracks if x["spotify_id"] not in present_ids and not added_to(added, x["spotify_id"], target)]
    for x in earlier:
        print(t(k("spotify.earlier_removed" if checked else "spotify.earlier_unchecked"), title=x["title"]))
    if only is not None:  # never more than the dry run showed and the user confirmed
        new = [x for x in new if x["spotify_id"] in only]
    held = 0
    if maximum is not None and len(new) > maximum:
        held = len(new) - maximum
        new = new[:maximum]
    held_text = t("spotify.held_back", max=maximum, count=held) if held else ""
    print(t(k("spotify.plan_apply" if apply else "spotify.plan_dry"), present=len(present), count=len(new),
            held=held_text))
    _show(new)
    added_now, rejected = [], []
    if apply and new:
        def remember(part):
            now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            for x in part:
                entry = added.get(x["spotify_id"])
                lists = entry.get("playlists") if isinstance(entry, dict) else None
                lists = [p for p in lists if isinstance(p, str)] if isinstance(lists, list) else []
                added[x["spotify_id"]] = {"time": now, "music_id": x["music_id"],
                                          "playlists": sorted(set(lists) | {playlist_id})}
            write_json_atomic(data / "added.json", added)
        added_now, rejected = sp.add_tracks(playlist_id, new, on_success=remember)
    for x in rejected:
        print(t("spotify.rejected", title=x["title"], spotify_id=x["spotify_id"]))
    extra = ""
    if earlier:
        extra += t(k("spotify.summary_removed"), count=len(earlier))
    if rejected:
        extra += t("spotify.summary_rejected", count=len(rejected))
    if held:
        extra += t("spotify.summary_held", count=held)
    if apply:  # in a dry run "added 0" right after "Would add: N" reads like a failure; plan_dry says it all
        print(t(k("spotify.summary"), added=len(added_now), present=len(present), skipped=n_skipped, extra=extra))
    if summary is not None:  # songs, present, added, rejected, public: what the start page shows
        summary.update({"new": len(new), "playlist": sp.playlist_name, "logged_in": sp.logged_in(),
                        "ids": [x["spotify_id"] for x in new], "target": sp.save_to,
                        "songs": [{k: x[k] for k in ("title", "spotify_title", "artists", "spotify_id")} for x in new],
                        "present": len(present), "added": len(added_now), "rejected": len(rejected),
                        "public": sp.new_is_public})
    if not apply and hint:  # the command to copy keeps --playlist and --max, or it would write somewhere else
        quoted = _shell_arg(sp.playlist_name) if sp.name_given else ""
        if quoted is None:  # a name no shell quoting keeps intact: no command to copy
            print(t("spotify.next_step_same"))
        else:
            flags = (f" --playlist {quoted}" if sp.name_given else "")
            flags += f" --max {maximum}" if maximum is not None else ""
            print(t("spotify.next_step", flags=flags) + ("" if maximum is not None else t("spotify.next_step_single")))
    return 0


def show(data, summary=None):
    """SAVE_TO=show: the songs you chose and the exact matches as a list with links. No Client ID, no login, no
    request; nothing is written."""
    classification = read_json(Path(data) / "classification.json")
    if classification is None:
        raise SpotifyError(t("spotify.classification_missing", command=COMMAND))
    messages = []
    tracks, skipped = choose_tracks(classification, read_json(Path(data) / "decisions.json", {}), messages)
    print(t("spotify.header_show"))
    print(t("spotify.selected_show", count=len(tracks), skipped=sum(skipped.values()),
            not_chosen=skipped["not_chosen"], unavailable=skipped["unavailable"], invalid=skipped["invalid_id"],
            duplicate=skipped["duplicate_in_run"]))
    for m in messages:
        print(m)
    for x in tracks:
        link = f"https://open.spotify.com/track/{x['spotify_id']}"
        print("  " + " · ".join(p for p in (x.get("spotify_title") or x["title"], x.get("artists"), link) if p))
    print(t("spotify.show_how", command=COMMAND))
    if summary is not None:
        summary.update({"new": 0, "target": SHOW, "ids": []})
    return 0


class _Arguments(argparse.ArgumentParser):
    """argparse with translated error messages, exit code 2."""

    def error(self, message):
        if message.startswith("unrecognized arguments:"):
            text = t("spotify.args_unknown", args=_clean(message.split(":", 1)[1].strip()))
        elif message.startswith("argument --max: expected one argument"):
            text = t("spotify.args_max")
        elif message.startswith("argument --max:"):
            text = _clean(message.split(":", 1)[1].strip())
        elif message.startswith("argument --lang:"):
            text = t("spotify.args_lang")
        else:
            text = t("spotify.args_invalid")
        print(t("spotify.error", message=text) + "\n" + t("spotify.args_allowed"), file=sys.stderr)
        raise SystemExit(2)


def _max_number(text):
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(t("spotify.args_max")) from None
    if value < 1:
        raise argparse.ArgumentTypeError(t("spotify.args_max"))
    return value


def parse_args(argv):
    p = _Arguments(prog=f"{COMMAND} add", add_help=False, allow_abbrev=False,
                   description=t("spotify.help_description"))
    p.add_argument("-h", "--help", action="help", help=t("spotify.help_help"))
    p.add_argument("--apply", action="store_true", help=t("spotify.help_apply"))
    p.add_argument("--login", action="store_true", help=t("spotify.help_login"))
    p.add_argument("--max", type=_max_number, default=None, metavar="N", help=t("spotify.help_max"))
    p.add_argument("--playlist", default=None, metavar="NAME",
                   help=t("spotify.help_playlist", name=default_playlist_name()))
    p.add_argument("--lang", choices=("en", "de"), default=None, help=t("spotify.help_lang"))
    return p.parse_args(argv)


def _lang_from(argv):
    """--lang has to be known before argparse prints anything."""
    for i, a in enumerate(argv):
        if a == "--lang" and i + 1 < len(argv) and argv[i + 1] in ("en", "de"):
            return argv[i + 1]
        if a.startswith("--lang=") and a.split("=", 1)[1] in ("en", "de"):
            return a.split("=", 1)[1]
    return None


def main(argv=None, hint=True, summary=None, only=None, **settings):
    utf8_output()
    argv = list(sys.argv[1:] if argv is None else argv)
    if _lang_from(argv):
        set_language(_lang_from(argv))
    try:
        args = parse_args(argv)
    except SystemExit as e:  # error (2) or -h (0)
        return e.code if isinstance(e.code, int) else 2
    sp = None
    try:
        if args.playlist is not None:
            settings.setdefault("playlist_name", args.playlist)
            settings.setdefault("save_to", PLAYLIST)
        sp = Spotify(data_dir(), **settings)
        return run(data_dir(), args.apply, args.max, args.login, sp=sp, hint=hint, summary=summary, only=only)
    except SpotifyError as e:
        print(t("spotify.error", message=e), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(t("spotify.cancelled"), file=sys.stderr)
        return 1
    except Exception as e:  # no traceback; message scrubbed like all others
        text = sp.scrub(e) if sp is not None else str(e)[:200]
        print(t("spotify.error", message=f"{type(e).__name__}: {_clean(text)}"), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

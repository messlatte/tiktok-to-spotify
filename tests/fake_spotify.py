"""Local fake of the Spotify Web API and accounts.spotify.com (http.server); records every call.

For tests only. The tokens are deliberately recognisable (...SECRET...), so tests can check that they show up nowhere.

Liked Songs as after Spotify's February 2026 migration: PUT/DELETE /me/library and GET /me/library/contains, each with
the query parameter `uris` (comma-separated spotify:track:... URIs, at most 40; 400 above). The token answer carries
the scopes the login asked for; a token this fake issued without user-library-read/-modify gets 403 there.
"""
import base64
import hashlib
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CODE = "CODE-SECRET-1"
REFRESH = "REFRESH-SECRET-1"
CLIENT_ID = "testclientid"


class FakeSpotify:
    def __init__(self, page_max=50, port=0):
        self.requests = []         # {"method","path","query","body","auth"}
        self.playlists = []        # {"id","name","owner":{"id"}}
        self.items = {}            # playlist id -> list of Spotify ids
        self.me = "user-test"
        self.page_max = page_max   # forces pages even for small amounts of data
        self.queued = {}           # (method, path) -> list of (status, headers, body), consumed first
        self.permanent = {}        # (method, path) -> (status, headers, body), every time
        self.wrong_state = False
        self.challenge = None
        self.token_counter = 0
        self.items_key = "item"
        self.invalid = set()       # Spotify ids for which POST /items answers 400 (like a nonexistent id)
        self.always_public = False  # like Spotify live on 2026-12-06: "public": false on creation is ignored
        self.liked = []            # the user's Liked Songs (Spotify ids, newest first)
        self.scope = None          # scope of the last /authorize
        self.token_scopes = {}     # access token issued here -> its scope
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, status, body=None, headers=None):
                raw = json.dumps(body).encode("utf-8") if body is not None else b""
                self.send_response(status)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method):
                url = urllib.parse.urlsplit(self.path)
                query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length).decode("utf-8") if length else ""
                if url.path == "/authorize":
                    return fake._authorize(self, query)
                if url.path == "/api/token":
                    return fake._token(self, dict(urllib.parse.parse_qsl(raw)))
                body = json.loads(raw) if raw else None
                with fake._lock:
                    fake.requests.append({"method": method, "path": url.path, "query": query, "body": body,
                                          "auth": self.headers.get("Authorization")})
                    key = (method, url.path)
                    if fake.queued.get(key):
                        status, headers, b = fake.queued[key].pop(0)
                        return self._reply(status, b, headers)
                    if key in fake.permanent:
                        status, headers, b = fake.permanent[key]
                        return self._reply(status, b, headers)
                    status, b = fake._api(method, url.path, query, body, self.headers.get("Authorization"))
                self._reply(status, b)

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

            def do_PUT(self):
                self._handle("PUT")

            def do_DELETE(self):
                self._handle("DELETE")

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)  # port 0: any free one
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    # -- accounts
    def _authorize(self, h, query):
        with self._lock:
            self.requests.append({"method": "GET", "path": "/authorize", "query": query, "body": None, "auth": None})
            self.challenge = query.get("code_challenge")
            self.scope = query.get("scope")
        state = "wrong-state" if self.wrong_state else query.get("state", "")
        target = query["redirect_uri"] + "?" + urllib.parse.urlencode({"code": CODE, "state": state})
        h.send_response(302)
        h.send_header("Location", target)
        h.send_header("Content-Length", "0")
        h.end_headers()

    def _token(self, h, form):
        with self._lock:
            self.requests.append({"method": "POST", "path": "/api/token", "query": {}, "body": form, "auth": None})
            queued = self.queued.get(("POST", "/api/token"))
            if queued:
                status, headers, b = queued.pop(0)
                return h._reply(status, b, headers)
            if form.get("client_id") != CLIENT_ID:
                return h._reply(400, {"error": "invalid_client"})
            if form.get("grant_type") == "authorization_code":
                v = form.get("code_verifier", "")
                expected = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
                if form.get("code") != CODE or expected != self.challenge:
                    return h._reply(400, {"error": "invalid_grant"})
                self.token_counter += 1
                access = f"ACCESS-TOKEN-SECRET-{self.token_counter}"
                scope = self.scope or "playlist-read-private playlist-modify-private"
                self.token_scopes[access] = scope
                return h._reply(200, {"access_token": access, "token_type": "Bearer", "expires_in": 3600,
                                      "refresh_token": REFRESH, "scope": scope})
            if form.get("grant_type") == "refresh_token" and form.get("refresh_token") == REFRESH:
                self.token_counter += 1
                # deliberately no new refresh_token and no scope (Spotify may leave both out)
                return h._reply(200, {"access_token": f"ACCESS-TOKEN-SECRET-{self.token_counter}",
                                      "token_type": "Bearer", "expires_in": 3600})
            return h._reply(400, {"error": "invalid_grant"})

    # -- API
    def _page(self, entries, query):
        limit = min(int(query.get("limit", 20)), self.page_max)
        offset = int(query.get("offset", 0))
        part = entries[offset:offset + limit]
        more = offset + limit < len(entries)
        return {"items": part, "limit": limit, "offset": offset, "total": len(entries),
                "next": (self.url + "/v1/x?offset=%d" % (offset + limit)) if more else None, "previous": None}

    def _library(self, method, path, query, auth):
        scope = self.token_scopes.get((auth or "").replace("Bearer ", "", 1))
        needed = "user-library-read" if method == "GET" else "user-library-modify"
        if scope is not None and needed not in scope.split():
            return 403, {"error": {"status": 403, "message": "Insufficient client scope"}}
        uris = [u for u in (query.get("uris") or "").split(",") if u]
        if not uris:
            return 400, {"error": {"status": 400, "message": "Missing required field: uris"}}
        if len(uris) > 40:
            return 400, {"error": {"status": 400, "message": "Too many ids requested"}}
        if not all(u.startswith("spotify:track:") for u in uris):
            return 400, {"error": {"status": 400, "message": "Unsupported URL / URI"}}
        ids = [u.rsplit(":", 1)[1] for u in uris]
        if method == "GET" and path == "/me/library/contains":
            return 200, [s in self.liked for s in ids]
        if path == "/me/library" and method == "PUT":
            if any(s in self.invalid for s in ids):
                return 400, {"error": {"status": 400, "message": "Invalid track uri"}}
            for s in ids:
                if s not in self.liked:
                    self.liked.insert(0, s)
            return 200, None
        if path == "/me/library" and method == "DELETE":
            self.liked = [s for s in self.liked if s not in ids]
            return 200, None
        return 405, {"error": {"status": 405, "message": "Method not allowed"}}

    def _api(self, method, path, query, body, auth=None):
        path = path[3:] if path.startswith("/v1") else path
        if path in ("/me/library", "/me/library/contains"):
            return self._library(method, path, query, auth)
        if method == "GET" and path == "/me":
            return 200, {"id": self.me}
        if method == "GET" and path == "/me/playlists":
            return 200, self._page(self.playlists, query)
        if method == "POST" and path == "/me/playlists":
            new = {"id": f"PLNEW{len(self.playlists):017d}", "name": body["name"],
                   "public": True if self.always_public else body.get("public"), "owner": {"id": self.me}}
            self.playlists.append(new)
            self.items[new["id"]] = []
            return 201, new
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "playlists" and parts[2] == "items":
            pid = parts[1]
            if pid not in self.items:
                return 404, {"error": {"status": 404, "message": "Not found."}}
            if method == "GET":
                entries = [{"added_at": "x", self.items_key: {"id": s, "type": "track"}} for s in self.items[pid]]
                return 200, self._page(entries, query)
            if method == "POST":
                uris = body["uris"]
                if any(u.rsplit(":", 1)[1] in self.invalid for u in uris):
                    return 400, {"error": {"status": 400, "message": "Invalid track uri"}}
                if len(uris) > 100:
                    return 400, {"error": {"status": 400, "message": "Too many items"}}
                self.items[pid].extend(u.rsplit(":", 1)[1] for u in uris)
                return 201, {"snapshot_id": "snap"}
        return 404, {"error": {"status": 404, "message": "unknown"}}

    # -- helpers for asserts
    def calls(self, method=None, path=None):
        return [a for a in self.requests if (method is None or a["method"] == method)
                and (path is None or a["path"] == path)]

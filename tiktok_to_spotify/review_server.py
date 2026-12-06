"""Local server for the review page (127.0.0.1 only, standard library only).

  GET  /                    <data>/review.html
  GET  /audio/<id>.mp3      <data>/audio/<id>.mp3   (with range support, type from the file bytes)
  GET  /cover/<id>.jpg      <data>/cover/<id>.jpg
  GET  /api/decisions       <data>/decisions.json (or {})
  POST /api/decision        {music_id, action: add|skip|reset, spotify_id?}

Decisions are written atomically (temp file + replace) with a timestamp. "Not this one" on an exact match is
simply "skip". There is no Spotify code here; adding to the playlist happens in a later step (`add`).

Usage: python -m tiktok_to_spotify.review_server [--port 8765]
"""
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .i18n import t
from .paths import data_dir, read_json, write_json_atomic

HOST, PORT = "127.0.0.1", 8765
SERVER_NAME = "tiktok-to-spotify"  # the launcher recognises "our" server by this Server: header
PID_HEADER = "X-Review-Server-Pid"
ACTIONS = ("add", "skip", "reset")
ID_RE = re.compile(r"^[0-9]{1,25}$")  # use with fullmatch; ASCII digits only
SPOTIFY_ID_RE = re.compile(r"^[0-9A-Za-z]{22}$")  # use with fullmatch only (otherwise "...\n" matches too)
MAX_BODY = 10_000
_write_lock = threading.Lock()


def audio_type(head: bytes) -> str:
    if head[4:8] == b"ftyp":
        return "audio/mp4"
    if head[:3] == b"ID3" or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    return "application/octet-stream"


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


def build_handler(data: Path, port: int):
    page = data / "review.html"  # = paths.page_path() for the data dir in use
    allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    # against DNS rebinding: foreign names that point to 127.0.0.1
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        server_version = SERVER_NAME

        def end_headers(self):
            # PID_HEADER: `--stop` only stops the process that answers on the port and names itself here.
            self.send_header(PID_HEADER, str(os.getpid()))
            # the page must not be framed by other sites (clickjacking)
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            super().end_headers()

        def log_message(self, fmt, *args):
            if not os.environ.get("TTS_QUIET"):  # the tests switch the log off
                sys.stderr.write("[review] " + fmt % args + "\n")

        def _json(self, status, obj):
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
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
            if path in ("/", "/review.html"):
                return self._file(page, "text/html; charset=utf-8")
            if path == "/api/decisions":
                return self._json(200, read_json(data / "decisions.json", {}))
            m = re.fullmatch(r"/audio/([0-9]{1,25})\.mp3", path)
            if m:
                return self._file(data / "audio" / f"{m.group(1)}.mp3")
            m = re.fullmatch(r"/cover/([0-9]{1,25})\.jpg", path)
            if m:
                return self._file(data / "cover" / f"{m.group(1)}.jpg", "image/jpeg")
            return self._json(404, {"error": t("server.not_found")})

        def do_POST(self):
            if self._foreign_host():
                return
            if self.path.split("?")[0] != "/api/decision":
                return self._json(404, {"error": t("server.not_found")})
            origin = self.headers.get("Origin")
            if origin is not None and origin not in allowed_origins:  # a foreign web page in the browser
                return self._json(403, {"error": t("server.foreign_origin")})
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json(400, {"error": t("server.content_type")})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length <= 0 or length > MAX_BODY:
                return self._json(400, {"error": t("server.body_missing")})
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return self._json(400, {"error": t("server.body_invalid")})
            status, answer = decide(data, body)
            return self._json(status, answer)

    return Handler


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # otherwise the port is shared with a foreign process that already holds it


def create_server(host=HOST, port=PORT):
    return Server((host, port), build_handler(data_dir(), port))


def main(argv):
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

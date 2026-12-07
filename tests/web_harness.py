"""Test harness for walking the start page in a browser: the real review server in this process, with fakes for
everything outside this computer. Never for real use.

  python tests/web_harness.py --port 19100 --root <empty scratch folder> [--lang en]

<root> gets data/, state/, settings.txt and export.zip (a made-up TikTok export with six sounds). The environment is
set before anything is imported: TTS_DATA_DIR, TTS_STATE_DIR, TTS_ENV_FILE (a .txt file), TTS_PAGE_URL (TikTok pages)
and TTS_SPOTIFY_PAGE_URL (Spotify track pages) point at a fake on 127.0.0.1; the Spotify Web API and login are
tests/fake_spotify.py, passed to review_server.create_server (login and add run in this process). Ports: --port for
the server, the next free ones from there for the fakes and the login callback (stay within 19100-19199).
Prints "READY <url>" when the server answers. GET <fake>/__state shows what the fake Spotify holds (Liked Songs,
playlists), for the walk's checks.
"""
import argparse
import io
import json
import os
import socket
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CLIENT_ID = "0123456789abcdef0123456789abcdef"  # made up; the fake accepts only this one
DETAIL_DELAY = 0.6  # seconds per TikTok answer, so the progress can be seen (the fast mode waits 1 s at most)


def sid(n):
    return f"Fk{n:020d}"  # 22 characters, made up


# six made-up sounds: (music id, title, author, official?, Spotify id or None); Spotify pages: id -> (title, artists)
SOUNDS = [
    ("7000000000000000001", "Morning Light", "Ada Vale", True, sid(1)),
    ("7000000000000000002", "Night Drive", "The Lanterns", True, sid(2)),
    ("7000000000000000003", "original sound - paperfan", "paperfan", False, sid(3)),
    ("7000000000000000004", "Paper Boats (sped up)", "Mira K", False, sid(4)),
    ("7000000000000000005", "original sound", "someone", False, None),
    ("7000000000000000006", "Glass Hearts", "Kite Season", True, sid(6)),
]
TRACKS = {sid(1): ("Morning Light", "Ada Vale"), sid(2): ("Night Drive", "The Lanterns"),
          sid(3): ("Paper Boats", "June Field"), sid(4): ("Paper Boats", "June Field"),
          sid(6): ("Glass Hearts (Remastered)", "Kite Season")}


def free_ports(start, count):
    found, port = [], start
    while len(found) < count and port < 19200:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                found.append(port)
            except OSError:
                pass
        port += 1
    if len(found) < count:
        raise OSError("not enough free ports in 19100-19199")
    return found


def export_zip():
    favorites = [{"Date": f"2026-11-{20 - i:02d} 10:00:00", "Link": f"https://www.tiktokv.com/share/music/{m}.html"}
                 for i, (m, *_rest) in enumerate(SOUNDS)]
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr("user_data_tiktok.json", json.dumps(
            {"Likes and Favorites": {"Favorite Sounds": {"FavoriteSoundList": favorites}}}))
    return raw.getvalue()


def pages_server(port, fake):
    """TikTok music pages and their API answer, the Spotify track pages, and /__state of the fake Spotify."""
    by_id = {m: (title, author, official, spotify) for m, title, author, official, spotify in SOUNDS}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, body, ctype, status=200):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = self.path
            if url.startswith("/tiktok/music/x-"):
                music_id = url.rsplit("-", 1)[1]
                return self.send(f"<!doctype html><title>x</title><script>fetch('/api/music/detail/?musicId={music_id}')"
                                 "</script>", "text/html; charset=utf-8")
            if url.startswith("/api/music/detail/?musicId="):
                time.sleep(DETAIL_DELAY)
                music_id = url.rsplit("=", 1)[1]
                title, author, official, spotify = by_id[music_id]
                music = {"id": music_id, "title": title, "authorName": author, "original": not official, "duration": 30,
                         "playUrl": f"http://127.0.0.1:{port}/clip.mp3",
                         "tt2dsp": {"tt_to_dsp_song_infos": [{"platform": 3, "song_id": spotify}] if spotify else []}}
                return self.send(json.dumps({"statusCode": 0, "musicInfo": {"music": music}}), "application/json")
            if url == "/clip.mp3":
                return self.send(b"ID3" + b"\x00" * 64, "audio/mpeg")
            if url.startswith("/spotify/track/"):
                spotify = url.rsplit("/", 1)[1]
                title, artist = TRACKS.get(spotify, ("Unknown", "Nobody"))
                return self.send(f'<html><head><meta property="og:title" content="{title}">'
                                 f'<meta property="og:description" content="{artist} · Single · Song · 2025">'
                                 '<meta name="music:duration" content="180"></head></html>', "text/html; charset=utf-8")
            if url == "/__state":
                return self.send(json.dumps({"liked": fake.liked, "playlists": fake.playlists, "items": fake.items}),
                                 "application/json")
            self.send("no", "text/plain", 404)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--root", required=True)
    p.add_argument("--lang", default="en")
    args = p.parse_args(argv)
    if not 19100 <= args.port <= 19199:
        raise SystemExit("--port must be within 19100-19199")
    root = Path(args.root)
    for sub in ("data", "state"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "export.zip").write_bytes(export_zip())
    server_port, fake_port, pages_port, callback_port = [args.port] + free_ports(args.port + 1, 3)
    os.environ.update({
        "TTS_DATA_DIR": str(root / "data"), "TTS_STATE_DIR": str(root / "state"),
        "TTS_ENV_FILE": str(root / "settings.txt"), "TTS_LANG": args.lang, "TTS_TEST_FAST": "1",
        "TTS_PAGE_URL": f"http://127.0.0.1:{pages_port}/tiktok/music/x-{{id}}",
        "TTS_SPOTIFY_PAGE_URL": f"http://127.0.0.1:{pages_port}/spotify/track/{{id}}",
        "PYTHONPATH": os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])),
    })
    sys.path[:0] = [str(ROOT), str(HERE)]
    import fake_spotify
    from tiktok_to_spotify import i18n, review_server

    i18n.utf8_output()
    fake_spotify.CLIENT_ID = CLIENT_ID
    fake = fake_spotify.FakeSpotify(port=fake_port)
    pages_server(pages_port, fake)
    server = review_server.create_server("127.0.0.1", server_port, spotify={
        "api_url": fake.url + "/v1", "accounts_url": fake.url, "redirect_port": callback_port, "login_timeout_s": 60})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"READY http://127.0.0.1:{server_port}/ fake=http://127.0.0.1:{pages_port} spotify={fake.url}", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

import contextlib
import io
import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from tiktok_to_spotify import i18n
from tiktok_to_spotify import review_server as srv

SID = "3hVmXq7RtB1cLw9ZpKe4Ns"  # synthetic: 22 alphanumeric characters


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data = Path(cls.tmp.name) / "data"
        (cls.data / "audio").mkdir(parents=True)
        (cls.data / "review.html").write_text("<html>page</html>", encoding="utf-8")
        (cls.data / "audio" / "123.mp3").write_bytes(b"\x00\x00\x00\x18ftypM4A 0123456789")
        (cls.data / "classification.json").write_text(
            json.dumps([{"music_id": "555", "candidate": {"spotify_id": SID}}]), encoding="utf-8")
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.build_handler(cls.data, 0))
        cls.port = cls.httpd.server_address[1]
        # the allowed origin depends on the port: build the handler again with the real one
        cls.httpd.RequestHandlerClass = srv.build_handler(cls.data, cls.port)
        cls.token = cls.httpd.RequestHandlerClass.token  # what the server puts into the pages it sends
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, None)

    def post(self, obj, raw=None, content_type="application/json", origin="ours", token="ours"):
        """Like the page: with our Origin and the token, unless a test passes others (None leaves the header out)."""
        body = raw if raw is not None else json.dumps(obj).encode("utf-8")
        req = urllib.request.Request(self.url + "/api/decision", data=body, method="POST",
                                     headers={"Content-Type": content_type})
        origin = self.url if origin == "ours" else origin
        token = self.token if token == "ours" else token
        if origin:
            req.add_header("Origin", origin)
        if token:
            req.add_header(srv.TOKEN_HEADER, token)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def get(self, path, **headers):
        req = urllib.request.Request(self.url + path, headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def test_post_writes_file_and_get_returns_it(self):
        status, answer = self.post({"music_id": "123", "action": "add", "spotify_id": SID})
        self.assertEqual(status, 200, answer)
        saved = json.loads((self.data / "decisions.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["123"]["action"], "add")
        self.assertEqual(saved["123"]["spotify_id"], SID)
        self.assertRegex(saved["123"]["time"], r"^\d{4}-\d\d-\d\dT")
        status, raw, _ = self.get("/api/decisions")
        self.assertEqual((status, json.loads(raw)["123"]["spotify_id"]), (200, SID))
        self.assertEqual([p.name for p in self.data.glob("*.tmp")], [], "no temp leftovers")

    def test_skip_and_reset(self):
        self.assertEqual(self.post({"music_id": "7", "action": "skip"})[0], 200)
        self.assertEqual(json.loads(self.get("/api/decisions")[1])["7"]["action"], "skip")
        self.assertEqual(self.post({"music_id": "7", "action": "reset"})[0], 200)
        self.assertEqual(json.loads(self.get("/api/decisions")[1])["7"]["action"], "reset")

    def test_add_without_id_takes_the_candidate_from_the_classification(self):
        status, answer = self.post({"music_id": "555", "action": "add"})
        self.assertEqual((status, answer["entry"]["spotify_id"]), (200, SID))

    def test_bad_action_gives_400(self):
        status, answer = self.post({"music_id": "123", "action": "delete"})
        self.assertEqual(status, 400)
        self.assertIn("action", answer["error"])
        self.assertEqual(self.post({"music_id": "123"})[0], 400)

    def test_bad_action_message_in_german(self):
        i18n.set_language("de")
        status, answer = self.post({"music_id": "123", "action": "delete"})
        self.assertEqual(status, 400)
        self.assertIn("Ungültige Aktion", answer["error"])
        self.assertIn("add, skip, reset", answer["error"])

    def test_more_400s(self):
        self.assertEqual(self.post({"music_id": "abc", "action": "skip"})[0], 400)
        self.assertEqual(self.post({"music_id": "123\n", "action": "skip"})[0], 400)  # fullmatch, not "$"
        self.assertEqual(self.post({"music_id": "\u0661\u0662\u0663", "action": "skip"})[0], 400)  # Arabic-Indic digits
        self.assertNotIn("123\n", json.loads(self.get("/api/decisions")[1]))
        self.assertEqual(self.post({"action": "skip"})[0], 400)
        self.assertEqual(self.post({"music_id": "1", "action": "add", "spotify_id": "short"})[0], 400)
        # "$" would let the line break through
        self.assertEqual(self.post({"music_id": "1", "action": "add", "spotify_id": SID + "\n"})[0], 400)
        self.assertEqual(self.post({"music_id": "1", "action": "add", "spotify_id": SID[:-1] + "-"})[0], 400)
        self.assertEqual(self.post({"music_id": "99999", "action": "add"})[0], 400)  # no candidate known
        self.assertEqual(self.post(None, raw=b"{broken")[0], 400)
        self.assertEqual(self.post([1, 2])[0], 400)
        self.assertEqual(self.post({"music_id": "1", "action": "skip"}, content_type="text/plain")[0], 400)

    def test_page_cannot_be_framed_and_names_its_pid(self):
        for path in ("/", "/api/decisions"):
            with self.subTest(path=path):
                status, _, headers = self.get(path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["X-Frame-Options"], "DENY")
                self.assertEqual(headers["Content-Security-Policy"], "frame-ancestors 'none'")
                self.assertEqual(headers[srv.PID_HEADER], str(os.getpid()))

    def test_foreign_origin_gives_403(self):
        self.assertEqual(self.post({"music_id": "1", "action": "skip"}, origin="https://evil.example")[0], 403)
        self.assertEqual(self.post({"music_id": "1", "action": "skip"}, origin=self.url)[0], 200)

    def test_missing_origin_or_token_gives_403(self):
        self.assertEqual(self.post({"music_id": "1", "action": "skip"}, origin=None)[0], 403)
        self.assertEqual(self.post({"music_id": "1", "action": "skip"}, token=None)[0], 403)
        self.assertEqual(self.post({"music_id": "1", "action": "skip"}, token=("y" if self.token[0] == "x" else "x") + self.token[1:])[0], 403)

    def request(self, method, path, host, data=None):
        headers = {"Host": host}
        if data is not None:
            headers.update({"Content-Type": "application/json", "Origin": self.url, srv.TOKEN_HEADER: self.token})
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_foreign_host_gives_403(self):
        body = json.dumps({"music_id": "1", "action": "skip"}).encode("utf-8")
        for host in (f"evil.example:{self.port}", "127.0.0.1", f"127.0.0.1:{self.port + 1}", f"127.0.0.1.evil.example:{self.port}"):
            with self.subTest(host=host):
                self.assertEqual(self.request("GET", "/api/decisions", host), 403)
                self.assertEqual(self.request("GET", "/", host), 403)
                self.assertEqual(self.request("POST", "/api/decision", host, body), 403)
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            with self.subTest(host=host):
                self.assertEqual(self.request("GET", "/api/decisions", host), 200)
                self.assertEqual(self.request("POST", "/api/decision", host, body), 200)

    def test_request_without_host_gives_403(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as c:
            c.sendall(b"GET /api/decisions HTTP/1.0\r\n\r\n")
            answer = b""
            while chunk := c.recv(4096):
                answer += chunk
        self.assertTrue(answer.startswith(b"HTTP/1.0 403"), answer[:40])

    def test_page_audio_range_and_404(self):
        status, raw, headers = self.get("/review.html")  # "/" is the start page
        self.assertEqual((status, raw), (200, b"<html>page</html>"))
        self.assertTrue(headers["Server"].startswith("tiktok-to-spotify"), headers["Server"])
        status, raw, headers = self.get("/audio/123.mp3")
        self.assertEqual((status, headers["Content-Type"]), (200, "audio/mp4"))  # type from the bytes, not from .mp3
        status, raw, headers = self.get("/audio/123.mp3", Range="bytes=4-7")
        self.assertEqual((status, raw, headers["Content-Range"]), (206, b"ftyp", "bytes 4-7/22"))
        self.assertEqual(self.get("/audio/999.mp3")[0], 404)
        self.assertEqual(self.get("/audio/..%2f..%2fpaths.py")[0], 404)
        self.assertEqual(self.get("/anything")[0], 404)
        status, raw, _ = self.get("/anything")
        self.assertEqual(json.loads(raw), {"error": "not found"})
        # browsers ask for it on every page: no icon, but no error in the console either
        self.assertEqual(self.get("/favicon.ico")[:2], (204, b""))

    def test_get_without_file_gives_empty_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = ThreadingHTTPServer(("127.0.0.1", 0), srv.build_handler(Path(tmp), 0))
            empty.RequestHandlerClass = srv.build_handler(Path(tmp), empty.server_address[1])  # the host check needs the port
            threading.Thread(target=empty.serve_forever, daemon=True).start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{empty.server_address[1]}/api/decisions") as r:
                    self.assertEqual(json.loads(r.read()), {})
            finally:
                empty.shutdown()
                empty.server_close()


class PortTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, None)

    def test_server_does_not_share_the_port(self):
        self.assertIs(srv.Server.allow_reuse_address, False)
        # the other process holds the port with SO_REUSEADDR, as the old server set it
        foreign = socket.socket()
        foreign.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        foreign.bind(("127.0.0.1", 0))
        foreign.listen()
        try:
            with self.assertRaises(OSError):
                srv.create_server("127.0.0.1", foreign.getsockname()[1]).server_close()
        finally:
            foreign.close()

    def busy_port_run(self):
        foreign = socket.socket()
        foreign.bind(("127.0.0.1", 0))
        foreign.listen()
        err, port = io.StringIO(), foreign.getsockname()[1]
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = srv.main(["review_server.py", "--port", str(port)])
        finally:
            foreign.close()
        return code, err.getvalue(), port

    def test_busy_port_gives_english_message_and_exit_1(self):
        i18n.set_language("en")
        code, err, port = self.busy_port_run()
        self.assertEqual(code, 1)
        self.assertIn(f"Error: port {port} is busy", err)
        self.assertNotIn("Traceback", err)

    def test_busy_port_message_in_german(self):
        i18n.set_language("de")
        code, err, port = self.busy_port_run()
        self.assertEqual(code, 1)
        self.assertIn(f"Fehler: Der Port {port} ist belegt", err)
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()

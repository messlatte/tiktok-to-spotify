"""The launcher starts the server as its own process, recognises a running one, reports a busy port, and stops
only a server that answers with our Server: header."""
import contextlib
import io
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from tiktok_to_spotify import i18n, launcher


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        (self.data / "review.html").write_text("<p>Review-Test</p>", encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"TTS_DATA_DIR": str(self.data), "TTS_QUIET": "1", "TTS_LANG": "en"})
        self.env.start()
        i18n.set_language("en")
        self.processes = []
        self.cwd = os.getcwd()

    def tearDown(self):
        os.chdir(self.cwd)
        i18n.set_language(None)
        for p in self.processes:
            p.terminate()
            p.wait(10)
        self.env.stop()
        self.tmp.cleanup()

    def start_server(self, port):
        state, process = launcher.start(port)
        self.processes.append(process)
        return state, process

    def test_starts_own_process_and_recognises_it_the_second_time(self):
        port = free_port()
        self.assertFalse(launcher.is_running(port))
        state, p = self.start_server(port)
        self.assertEqual(state, "started")
        self.assertIsNone(p.poll())  # own process, not a thread of this test
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/review.html", timeout=5) as r:
            self.assertIn("Review-Test", r.read().decode("utf-8"))
            self.assertTrue(r.headers["Server"].startswith("tiktok-to-spotify"))
        self.assertEqual(launcher.start(port), ("already_running", None))
        self.assertTrue((self.data / "review-server.log").exists())
        self.assertTrue(launcher.is_running(port))

    def test_starts_from_any_current_directory(self):
        os.chdir(tempfile.gettempdir())
        port = free_port()
        state, _ = self.start_server(port)
        self.assertEqual(state, "started")
        self.assertTrue(launcher.is_running(port))

    def test_busy_port_reports_error_with_log(self):
        port = free_port()
        with socket.socket() as foreign:  # a foreign program holds the port and does not answer like our server
            foreign.bind(("127.0.0.1", port))
            foreign.listen(1)
            with self.assertRaises(RuntimeError) as error:
                launcher.start(port, wait=15)
        self.assertIn("review-server.log", str(error.exception))
        self.assertIn(str(port), str(error.exception))
        self.assertIn("exited immediately", str(error.exception))
        self.assertIn("--port 8770", str(error.exception))  # the way out, and the main command really has it

    def test_a_failed_start_on_a_busy_port_keeps_the_running_server_stoppable(self):
        port = free_port()
        self.start_server(port)  # the tool already runs on its other port
        busy = free_port()
        with socket.socket() as foreign:  # someone starts it again without --port, and that port is taken
            foreign.bind(("127.0.0.1", busy))
            foreign.listen(1)
            with self.assertRaises(RuntimeError):
                launcher.start(busy, wait=15)
        code, message = launcher.stop(port)
        self.assertEqual(code, 0, message)
        self.assertFalse(launcher.is_running(port))

    def test_stop_on_the_wrong_port_keeps_the_server_on_the_other_port_stoppable(self):
        port = free_port()
        self.start_server(port)
        code, message = launcher.stop(free_port())  # e.g. review --stop without the --port it was started with
        self.assertEqual(code, 0, message)
        self.assertIn("No review server is running", message)
        code, message = launcher.stop(port)
        self.assertEqual(code, 0, message)
        self.assertFalse(launcher.is_running(port))

    def test_busy_port_message_in_german(self):
        i18n.set_language("de")
        port = free_port()
        with socket.socket() as foreign:
            foreign.bind(("127.0.0.1", port))
            foreign.listen(1)
            with self.assertRaises(RuntimeError) as error:
                launcher.start(port, wait=15)
        self.assertIn("hat sich sofort beendet", str(error.exception))

    def test_writes_the_pid_file_and_main_reports_the_state(self):
        port = free_port()
        out = io.StringIO()
        with mock.patch("webbrowser.open") as opened, contextlib.redirect_stdout(out):
            self.assertEqual(launcher.main(["launcher.py", "--port", str(port), "--no-browser"]), 0)
            opened.assert_not_called()
            self.assertIn(f"Started (keeps running in the background): http://127.0.0.1:{port}/", out.getvalue())
            self.assertEqual(launcher.main(["launcher.py", "--port", str(port)]), 0)
            opened.assert_called_once_with(f"http://127.0.0.1:{port}/")
        self.assertIn(f"Already running: http://127.0.0.1:{port}/", out.getvalue())
        try:
            pid = int((self.data / "review-server.pid").read_text(encoding="ascii"))
            self.assertGreater(pid, 0)
        finally:  # this server was not started through self.start_server, so stop it here
            self.assertEqual(launcher.stop(port)[0], 0)

    def test_stop_ends_our_server_and_removes_the_pid_file(self):
        port = free_port()
        state, p = self.start_server(port)
        self.assertTrue((self.data / "review-server.pid").is_file())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(launcher.main(["launcher.py", "--port", str(port), "--stop"]), 0)
        self.assertIn("Stopped the review server", out.getvalue())
        self.assertFalse(launcher.is_running(port))
        self.assertFalse((self.data / "review-server.pid").exists())
        p.wait(10)
        self.assertIsNotNone(p.poll())

    def test_stop_without_a_server_changes_nothing_and_does_not_kill_the_pid_in_the_file(self):
        port = free_port()
        # an unrelated process whose pid stands in a stale pid file: it must survive
        bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.processes.append(bystander)
        (self.data / "review-server.pid").write_text(str(bystander.pid), encoding="ascii")
        code, message = launcher.stop(port)
        self.assertEqual(code, 0)
        self.assertIn(f"No review server is running on port {port}", message)
        time.sleep(0.3)
        self.assertIsNone(bystander.poll(), "the unrelated process was killed")

    def test_stop_ignores_a_foreign_service_on_the_port(self):
        bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.processes.append(bystander)
        (self.data / "review-server.pid").write_text(str(bystander.pid), encoding="ascii")
        with socket.socket() as foreign:  # holds the port, answers nothing: not our Server: header
            foreign.bind(("127.0.0.1", 0))
            foreign.listen(1)
            port = foreign.getsockname()[1]
            code, _ = launcher.stop(port)
        self.assertEqual(code, 0)
        self.assertIsNone(bystander.poll(), "a process was killed although the port is not ours")

    def test_stop_with_a_pid_file_of_another_process_kills_nothing(self):
        # our server answers on the port, but the pid file names another process (stale file, reused pid,
        # or our server of another data folder): neither the bystander nor the server may be killed
        port = free_port()
        _, p = self.start_server(port)
        self.assertEqual(launcher.server_pid(port), p.pid)
        bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.processes.append(bystander)
        (self.data / "review-server.pid").write_text(str(bystander.pid), encoding="ascii")
        code, message = launcher.stop(port)
        self.assertEqual(code, 1)
        self.assertIn("was probably started from another copy of this tool, so it wasn't stopped", message)
        time.sleep(0.3)
        self.assertIsNone(bystander.poll(), "the process named in the pid file was killed")
        self.assertIsNone(p.poll(), "the server was killed although the pid file does not name it")
        self.assertTrue(launcher.is_running(port))

    def test_stop_against_an_older_server_without_pid_header_kills_nothing(self):
        # finding 2.6: a server that answers like ours but names no pid gets its own message
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Old(BaseHTTPRequestHandler):
            server_version = launcher.SERVER_NAME + "/0.9"
            sys_version = ""

            def do_GET(self):
                body = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Old)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        port = httpd.server_address[1]
        self.assertEqual(launcher.server_pid(port), 0)
        bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.processes.append(bystander)
        (self.data / "review-server.pid").write_text(str(bystander.pid), encoding="ascii")
        code, message = launcher.stop(port)
        self.assertEqual(code, 1)
        self.assertIn("from an older version of this tool", message)
        time.sleep(0.3)
        self.assertIsNone(bystander.poll(), "the process named in the pid file was killed")

    def test_stop_without_pid_file_says_so(self):
        port = free_port()
        _, p = self.start_server(port)
        (self.data / "review-server.pid").unlink()
        code, message = launcher.stop(port)
        self.assertEqual(code, 1)
        self.assertIn("no pid file", message)
        self.assertTrue(launcher.is_running(port), "the server must keep running when it cannot be identified")

    def test_stop_message_in_german(self):
        i18n.set_language("de")
        code, message = launcher.stop(free_port())
        self.assertEqual(code, 0)
        self.assertIn("läuft kein Auswahl-Server", message)


if __name__ == "__main__":
    unittest.main()

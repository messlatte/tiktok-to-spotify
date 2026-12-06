"""Starts the review server in the background if it is not already running, and opens the page in the browser.

The server keeps running without a window, independent of the terminal that started it, until the computer
restarts or you run `--stop`. A second start does not start a second server, it only opens the page.
Log: <data>/review-server.log. The server's pid is kept in <data>/review-server.pid.

Usage: python -m tiktok_to_spotify.launcher [--port 8765] [--no-browser] [--stop]
"""
import os
import signal
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from .i18n import t
from .paths import ROOT, data_dir
from .review_server import SERVER_NAME

PORT = 8765


def is_running(port: int, timeout: float = 1.0) -> bool:
    """True if our review server answers on the port (not just any other service)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/decisions", timeout=timeout) as r:
            return r.status == 200 and (r.headers.get("Server") or "").startswith(SERVER_NAME)
    except (OSError, ValueError):
        return False


def _python_with_console() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        return str(exe.with_name("python.exe"))  # pythonw has no stderr; the server writes its log there
    return str(exe)


def pid_path() -> Path:
    return data_dir() / "review-server.pid"


def start(port: int = PORT, wait: float = 15.0):
    """Returns ("already_running", None) or ("started", process); RuntimeError if it does not come up."""
    if is_running(port):
        return "already_running", None
    data = data_dir()
    data.mkdir(parents=True, exist_ok=True)
    log_path = data / "review-server.log"
    # -m with cwd = repository root works from any current directory of the caller
    command = [_python_with_console(), "-m", "tiktok_to_spotify.review_server", "--port", str(port)]
    with open(log_path, "ab") as log:
        def spawn(extra_flags):
            if os.name == "nt":
                flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP | extra_flags
                return subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log,
                                        stderr=subprocess.STDOUT, creationflags=flags)
            return subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, start_new_session=True)
        try:  # detach from the caller's job object so the server outlives it
            process = spawn(getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0))
        except OSError:  # the job does not allow breaking away
            process = spawn(0)
    pid_path().write_text(str(process.pid), encoding="ascii")
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if is_running(port):
            return "started", process
        if process.poll() is not None:
            raise RuntimeError(t("launcher.exited", code=process.returncode, port=port, log=log_path))
        time.sleep(0.2)
    raise RuntimeError(t("launcher.no_answer", seconds=f"{wait:.0f}", log=log_path))


def stop(port: int = PORT, wait: float = 10.0):
    """Stops the review server on the port. Only does so after checking that the process on that port answers
    with our Server: header, so a pid file that is stale or points to an unrelated process never gets killed
    blindly. Returns (code, message)."""
    pid_file = pid_path()
    if not is_running(port):
        pid_file.unlink(missing_ok=True)  # stale: the process it names is gone or no longer ours
        return 0, t("launcher.stop_not_running", port=port)
    try:
        pid = int(pid_file.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 1, t("launcher.stop_no_pid", port=port, pidfile=pid_file)
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass  # already gone; the check below decides
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if not is_running(port):
            pid_file.unlink(missing_ok=True)
            return 0, t("launcher.stop_done", pid=pid)
        time.sleep(0.2)
    return 1, t("launcher.stop_failed", pid=pid, port=port)


def main(argv):
    port = int(argv[argv.index("--port") + 1]) if "--port" in argv else PORT
    if "--stop" in argv:
        code, message = stop(port)
        print(message, file=sys.stderr if code else sys.stdout)
        return code
    try:
        state, _ = start(port)
    except RuntimeError as e:
        print(t("launcher.error", message=e), file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{port}/"
    print(t("launcher.already_running" if state == "already_running" else "launcher.started", url=url))
    if "--no-browser" not in argv:
        webbrowser.open(url)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

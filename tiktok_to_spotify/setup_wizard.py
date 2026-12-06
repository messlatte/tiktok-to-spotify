"""Guided setup of the user's own Spotify app (`tiktok-to-spotify setup`).

Spotify's Development Mode allows only a few users per app, so there is no shared app: everybody creates their own
(about five minutes, once). Each step checks what it can: the redirect port is free, the Client ID has the right form,
the login works, and the API answers with the new token.
"""
import os
import re
import socket
import tempfile
import webbrowser
from pathlib import Path

from .i18n import t
from .paths import ROOT, data_dir
from . import spotify_add

DASHBOARD = "https://developer.spotify.com/dashboard"
CLIENT_ID_RE = re.compile(r"[0-9a-fA-F]{32}")
STEPS = 5


def redirect_uri(port=spotify_add.REDIRECT_PORT):
    return f"http://127.0.0.1:{port}/callback"


def port_free(port):
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def valid_client_id(text):
    return bool(CLIENT_ID_RE.fullmatch((text or "").strip()))


def saved_client_id(path):
    return spotify_add.client_id_in_file(path)  # the same rule as `add`: the first SPOTIFY_CLIENT_ID= line


def _press_enter(input_fn, prompt):
    try:
        input_fn(prompt)
    except EOFError:
        return False
    return True


def write_client_id(path, client_id):
    """Set SPOTIFY_CLIENT_ID in the .env file, keep every other line. Starts from .env.example if there is no .env.
    Written atomically (temp file + replace)."""
    path = Path(path)
    if path.is_file():
        lines = path.read_text(encoding="utf-8").splitlines()
    elif (ROOT / ".env.example").is_file():
        lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    else:
        lines = []
    new_line = f"SPOTIFY_CLIENT_ID={client_id.strip()}"
    for i, line in enumerate(lines):
        if line.strip().startswith("SPOTIFY_CLIENT_ID="):
            lines[i] = new_line
            break
    else:
        lines.append(new_line)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def run(input_fn=input, output=print, open_browser=None, settings=None):
    """Returns 0 when the app works, 1 otherwise. settings go to spotify_add.Spotify (tests use a fake Spotify)."""
    from .cli import ask  # late import: cli imports this module lazily too

    settings = dict(settings or {})
    open_browser = open_browser or settings.get("open_browser") or webbrowser.open
    port = settings.get("redirect_port", spotify_add.REDIRECT_PORT)
    redirect = redirect_uri(spotify_add.REDIRECT_PORT)
    command = spotify_add.COMMAND
    env_path = spotify_add.env_file()

    def step(number, name):
        output("")
        output(t("setup.step", number=number, total=STEPS, name=t(name)))

    output(t("setup.title", steps=STEPS))
    if port and not port_free(port):
        output(t("setup.port_busy", port=port))
        return 1

    step(1, "setup.s1_name")
    output(t("setup.s1_text"))
    if not ask(t("setup.s1_ask"), default=False, input_fn=input_fn):
        output(t("setup.s1_no", command=command))
        return 1

    existing = saved_client_id(env_path)
    if existing and valid_client_id(existing):
        output("")
        output(t("setup.existing", path=env_path.name))
        replace = ask(t("setup.replace"), default=False, input_fn=input_fn)
    else:
        replace = True

    if replace:
        step(2, "setup.s2_name")
        output(t("setup.s2_text", url=DASHBOARD))
        if not _press_enter(input_fn, t("setup.press_enter_open")):
            return 1
        if open_browser(DASHBOARD) is False:
            output(t("setup.s2_manual", url=DASHBOARD))

        step(3, "setup.s3_name")
        output(t("setup.s3_text", redirect=redirect))
        if not _press_enter(input_fn, t("setup.press_enter_saved")):
            return 1

        step(4, "setup.s4_name")
        output(t("setup.s4_text"))
        while True:
            try:
                client_id = input_fn(t("setup.s4_ask")).strip()
            except EOFError:
                return 1
            if valid_client_id(client_id):
                break
            output(t("setup.s4_invalid"))
        write_client_id(env_path, client_id)
        output(t("setup.s4_saved", path=env_path.name))
    else:
        client_id = existing
    if os.environ.get("SPOTIFY_CLIENT_ID") and os.environ["SPOTIFY_CLIENT_ID"] != client_id:
        # `add` uses the environment variable, so the test below must use it too (or the login would test an app
        # that `add` never talks to, and the refresh an hour later fails with invalid_client)
        output(t("setup.env_override", path=env_path.name))
        client_id = os.environ["SPOTIFY_CLIENT_ID"]

    step(5, "setup.s5_name")
    output(t("setup.s5_text", redirect=redirect, command=command))
    settings.setdefault("open_browser", open_browser)
    settings.setdefault("output", output)
    try:
        sp = spotify_add.Spotify(data_dir(), client_id=client_id, **settings)
        sp.login()
        sp.request("GET", "/me/playlists", {"limit": 1})
    except spotify_add.SpotifyError as e:
        output(t("setup.s5_failed", message=e))
        if getattr(e, "status", None) == 403:
            output(t("setup.s5_hint_403"))
        return 1
    output(t("setup.s5_ok"))
    output("")
    output(t("setup.done", command=command))
    return 0

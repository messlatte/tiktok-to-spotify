"""The one command: `tiktok-to-spotify` (or `python -m tiktok_to_spotify`).

  tiktok-to-spotify <export.zip>        same as `run`
  tiktok-to-spotify run <export>        read the export, look up every sound, sort them, open the review page
  tiktok-to-spotify review [--stop]     open the review page again (or stop its background server)
  tiktok-to-spotify add [--apply]       dry run, then asks before adding your choices to Spotify
  tiktok-to-spotify setup               choose where songs go (Liked Songs, a playlist, just show), then set up
                                        your own Spotify app, step by step (once)
  tiktok-to-spotify login               log in to Spotify again
  tiktok-to-spotify status              what's done and what comes next
  tiktok-to-spotify                     (no command) the start page in your browser: everything above, step by step
  tiktok-to-spotify check               check Python, Playwright and the browser
  --lang en|de                          language of the messages (default: your system's)

Each step of `run` is its own process (like the separate scripts before), so a crash in one step can't leave the
others half done; the exit code of the first failing step is passed on (2 = TikTok showed a captcha or stopped
answering, see tiktok_metadata.py).
"""
import argparse
import contextlib
import importlib.util
import io
import os
import subprocess
import sys
from pathlib import Path

from . import i18n, pipeline
from .i18n import t
from .paths import ROOT, checkout_dir, data_dir, read_json, user_state_dir

COMMAND = i18n.COMMAND
COMMANDS = ("run", "review", "add", "setup", "login", "status", "check")
MIN_PYTHON = (3, 10)  # what the current Playwright for Python needs


def interactive():
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def ask(question, default=False, input_fn=input):
    """Yes/no question; Enter takes the default. Accepts y/yes, and j/ja in German."""
    hint = t("cli.yes_no_default_yes") if default else t("cli.yes_no_default_no")
    while True:
        try:
            answer = input_fn(f"{question} {hint} ").strip().lower()
        except EOFError:
            return default
        if not answer:
            return default
        if answer in ("y", "yes", "j", "ja"):
            return True
        if answer in ("n", "no", "nein"):
            return False
        print(t("cli.yes_no_again"))


# ---------------------------------------------------------------- prerequisites

def browser_version():
    """Starts the browser `run` would use for a moment. Returns its version, or raises tiktok_metadata.BrowserMissing."""
    from . import tiktok_metadata

    p = tiktok_metadata.start_playwright()
    try:
        browser = tiktok_metadata.launch_browser(p)
        try:
            return browser.version
        finally:
            browser.close()
    finally:
        p.stop()


def check_prerequisites(with_browser=False, out=print):
    """Prints one line per prerequisite. Returns True when everything needed for `run` is there: Python, Playwright
    for Python and (with_browser) a browser that starts."""
    ok = True
    py = sys.version_info
    out(t("cli.check_python", version=f"{py.major}.{py.minor}.{py.micro}"))
    if py < MIN_PYTHON:
        out(t("cli.check_python_old"))
        ok = False
    if importlib.util.find_spec("playwright") is None:
        out(t("cli.check_playwright_missing"))
        return False
    out(t("cli.check_playwright"))
    if with_browser:
        from . import tiktok_metadata

        try:
            out(t("cli.check_browser", version=browser_version()))
        except tiktok_metadata.BrowserMissing as e:
            out(str(e))
            ok = False
    return ok


# ---------------------------------------------------------------- steps

def _step(number, total, name, command, env):
    print("\n" + t("cli.step", number=number, total=total, name=name), flush=True)
    r = subprocess.run(command, cwd=ROOT, env=env)
    if r.returncode != 0:
        print("\n" + t("cli.step_failed", name=name, code=r.returncode), file=sys.stderr)
    return r.returncode


def _env():
    env = dict(os.environ)
    env["TTS_LANG"] = i18n.language()
    if checkout_dir():  # the starters run the checkout without installing it; an installed package needs no help
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = str(checkout_dir()) + (os.pathsep + existing if existing else "")
    return env


def counts(classification):
    result = {k: 0 for k in ("exact", "check", "unknown", "unavailable")}
    for e in classification or []:
        if e.get("category") in result:
            result[e["category"]] += 1
    return result


def cmd_run(args):
    export = Path(args.export).expanduser()
    if not export.exists():
        print(t("cli.export_not_found", path=export), file=sys.stderr)
        print(t("cli.export_how"), file=sys.stderr)
        return 1
    if not check_prerequisites(out=lambda s: None):
        check_prerequisites()
        return 1
    py, env = sys.executable, _env()
    steps = pipeline.steps(export, refetch=args.refetch, accept_missing=args.accept_missing)
    for number, (name, command) in enumerate(steps, 1):
        code = _step(number, len(steps) + 1, name, command, env)
        if code:
            if code == 2:
                print(t("cli.resume_hint", command=COMMAND, path=args.export), file=sys.stderr)
            return code
    launcher_args = [py, "-m", "tiktok_to_spotify.launcher", "--review"]
    if args.port:
        launcher_args += ["--port", str(args.port)]
    if args.no_browser:
        launcher_args.append("--no-browser")
    code = _step(len(steps) + 1, len(steps) + 1, t("cli.step_review"), launcher_args, env)
    if code:
        return code
    print("\n" + t("cli.after_run", command=COMMAND))
    return 0


def cmd_review(args):
    if not args.stop and not (data_dir() / "review.html").exists():  # --stop also ends a server without a page
        print(t("cli.no_page_yet", command=COMMAND), file=sys.stderr)
        return 1
    if not args.stop and (data_dir() / "classification.json").exists():
        # rebuilt every time: the texts follow where songs go now (SAVE_TO may have changed in the setup), and the
        # group "already there" follows what `add` has written since. The server reads the file on every request.
        from . import review_page

        with contextlib.redirect_stdout(io.StringIO()):
            review_page.main([])
    command = [sys.executable, "-m", "tiktok_to_spotify.launcher", "--review"]
    if args.port:
        command += ["--port", str(args.port)]
    if args.stop:
        command.append("--stop")
    if args.no_browser:
        command.append("--no-browser")
    return subprocess.run(command, cwd=ROOT, env=_env()).returncode


def cmd_add(args, input_fn=input, settings=None):
    from . import setup_wizard, spotify_add

    settings = settings or {}
    talk = interactive() if args.interactive is None else args.interactive
    passthrough = []
    if args.max is not None:
        passthrough += ["--max", str(args.max)]
    if args.playlist:
        passthrough += ["--playlist", args.playlist]

    def target():  # --playlist means a playlist for this run; otherwise SAVE_TO from .env (missing: liked)
        return spotify_add.PLAYLIST if args.playlist else spotify_add.read_save_to()
    try:
        save_to = target()
    except spotify_add.SpotifyError as e:
        print(t("spotify.error", message=e), file=sys.stderr)
        return 1
    if save_to == spotify_add.SHOW:  # only a list with links: no Spotify app, no login, nothing to ask
        return spotify_add.main(passthrough, hint=False, **settings)
    try:
        spotify_add.read_client_id()
    except spotify_add.SpotifyError:
        if not talk:
            missing = t("spotify.client_id_missing", command=COMMAND, path=spotify_add.env_file())
            print(t("spotify.error", message=missing), file=sys.stderr)
            return 1
        print(t("cli.add_needs_setup"))
        if not ask(t("cli.ask_setup_now"), default=True, input_fn=input_fn):
            return 1
        code = setup_wizard.run(input_fn=input_fn, settings=settings)
        if code:
            return code
        save_to = target()  # the setup has just asked where songs go
        if save_to == spotify_add.SHOW:
            return spotify_add.main(passthrough, hint=False, **settings)
    if args.apply:
        return spotify_add.main(["--apply", *passthrough], **settings)
    if talk:
        sp = spotify_add.Spotify(data_dir(), save_to=save_to, **settings)
        liked = save_to == spotify_add.LIKED
        login_args = ["--login", *(["--playlist", args.playlist] if args.playlist else [])]
        if not sp.logged_in() or not sp.has_scopes():
            if not sp.logged_in():
                print(t("cli.add_login_first_liked" if liked else "cli.add_login_first"))
            else:  # logged in for the other target: the dry run would stop with the same advice
                print(t(f"cli.add_login_scope_{save_to}"))
            if ask(t("cli.ask_login_now"), default=True, input_fn=input_fn):
                code = spotify_add.main(login_args, **settings)
                if code:
                    return code
    summary = {}
    code = spotify_add.main(passthrough, hint=not talk, summary=summary, **settings)
    if code or not talk:
        return code
    if not summary.get("new"):
        return 0
    question = "cli.ask_apply_liked" if summary.get("target") == spotify_add.LIKED else "cli.ask_apply"
    if ask(t(question, count=summary["new"], playlist=summary.get("playlist", "")), default=False,
           input_fn=input_fn):  # the yes covers exactly the songs listed: clicks made meanwhile don't widen it
        # ... and exactly the target the question named, even if .env changed meanwhile
        return spotify_add.main(["--apply", *passthrough], only=set(summary.get("ids") or []),
                                save_to=summary.get("target") or save_to, **settings)
    print(t("cli.add_not_applied", command=COMMAND))
    return 0


def cmd_setup(args, input_fn=input, settings=None):
    from . import setup_wizard

    return setup_wizard.run(input_fn=input_fn, settings=settings or {})


def cmd_login(args, settings=None):
    """`login --playlist` asks for the playlist permissions whatever SAVE_TO says (what `add --playlist` needs)."""
    from . import spotify_add

    settings = dict(settings or {})
    if getattr(args, "playlist", False):
        settings["save_to"] = spotify_add.PLAYLIST
    return spotify_add.main(["--login"], **settings)


def places():
    """Where settings and data are read from and written to, and the other candidates that exist but are ignored:
    (settings file in use, [settings files not used], data folder in use, [data folders not used]). Only looks
    whether they exist, never at what is in them."""
    from . import spotify_add

    def same(a, b):
        return a.resolve() == b.resolve()

    used_env, used_data = spotify_add.env_file(), data_dir()
    checkout = checkout_dir()
    settings = [user_state_dir() / "settings.env"] + ([checkout / ".env"] if checkout else [])
    folders = [user_state_dir() / "data"] + ([checkout / "data"] if checkout else [])
    return (used_env, [p for p in settings if not same(p, used_env) and p.is_file()],
            used_data, [p for p in folders if not same(p, used_data) and p.is_dir()])


def show_places(out=print):
    used_env, other_env, used_data, other_data = places()
    out(t("cli.places_settings", path=used_env))
    for path in other_env:
        out(t("cli.places_ignored", path=path))
    out(t("cli.places_data", path=used_data))
    for path in other_data:
        out(t("cli.places_ignored", path=path))


def cmd_start(args):
    """No command: start the local server in the background (if it isn't running) and open the start page, where
    the whole setup and run happen in the browser."""
    from . import launcher

    port = getattr(args, "start_port", None)
    return launcher.main(["launcher"] + (["--port", str(port)] if port is not None else []))


def cmd_status(args, out=print):
    code = _status(args, out)
    show_places(out)
    return code


def _status(args, out=print):
    from . import spotify_add

    data = data_dir()
    favorites = read_json(data / "favorites.json")
    if favorites is None:
        out(t("cli.status_nothing", command=COMMAND))
        out(t("cli.export_how"))
        return 0
    out(t("cli.status_favorites", count=len(favorites), path=data))
    classification = read_json(data / "classification.json")
    if classification is None:
        out(t("cli.status_not_classified", command=COMMAND))
        return 0
    c = counts(classification)
    out(t("classify.summary", total=len(classification), **c))
    decisions = read_json(data / "decisions.json", {}) or {}
    decided = sum(1 for v in decisions.values() if isinstance(v, dict) and v.get("action") in ("add", "skip"))
    out(t("cli.status_decided", count=decided, total=c["check"] + c["unknown"]))
    added = read_json(data / "added.json", {}) or {}
    added = added if isinstance(added, dict) else {}
    record = read_json(data / "playlist.json", {}) or {}
    record = record if isinstance(record, dict) else {}
    name = record.get("name") or spotify_add.default_playlist_name()
    try:
        save_to = spotify_add.read_save_to()
        out(t(f"cli.status_target_{save_to}", command=COMMAND, playlist=name))
    except spotify_add.SpotifyError as e:
        save_to = None
        out(t("spotify.error", message=e))
    if save_to == spotify_add.LIKED:
        count = sum(1 for sid in added if spotify_add.added_to(added, sid, spotify_add.LIKED))
        if count:
            out(t("cli.status_added_liked", count=count))
    elif save_to == spotify_add.PLAYLIST:
        count = sum(1 for sid in added if spotify_add.added_to(added, sid, record.get("id")))
        if count:
            out(t("cli.status_added", count=count, playlist=name))
    if save_to == spotify_add.SHOW:
        out(t("cli.status_next_show", command=COMMAND))
        return 0
    try:
        spotify_add.read_client_id()
        configured = True
    except spotify_add.SpotifyError:
        configured = False
    if not configured:
        out(t("cli.status_next_setup", command=COMMAND))
    out(t("cli.status_next", command=COMMAND))
    return 0


def cmd_check(args):
    ok = check_prerequisites(with_browser=True)
    from . import spotify_add

    try:
        spotify_add.read_client_id()
        print(t("cli.check_spotify_configured"))
    except spotify_add.SpotifyError:
        print(t("cli.check_spotify_missing", command=COMMAND))
    show_places()
    print(t("cli.check_ok") if ok else t("cli.check_failed"))
    return 0 if ok else 1


# ---------------------------------------------------------------- arguments

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        print(t("cli.error", message=message), file=sys.stderr)
        print(t("cli.usage_hint", command=COMMAND), file=sys.stderr)
        raise SystemExit(2)


def build_parser():
    p = _Parser(prog=COMMAND, description=t("cli.help_description"), allow_abbrev=False)
    p.add_argument("--lang", choices=i18n.LANGUAGES, help=t("cli.help_lang"))
    # another program may hold 8765 (the Anki add-on AnkiConnect does by default): the start page needs a way out
    p.add_argument("--port", type=int, dest="start_port", help=t("cli.help_port"))
    sub = p.add_subparsers(dest="command", metavar="<command>", parser_class=_Parser)

    r = sub.add_parser("run", help=t("cli.help_run"), description=t("cli.help_run"), allow_abbrev=False)
    r.add_argument("export", help=t("cli.help_export"))
    r.add_argument("--refetch", action="store_true", help=t("cli.help_refetch"))
    r.add_argument("--accept-missing", action="store_true", help=t("cli.help_accept_missing"))
    r.add_argument("--no-browser", action="store_true", help=t("cli.help_no_browser"))
    r.add_argument("--port", type=int, help=t("cli.help_port"))

    v = sub.add_parser("review", help=t("cli.help_review"), description=t("cli.help_review"), allow_abbrev=False)
    v.add_argument("--stop", action="store_true", help=t("cli.help_stop"))
    v.add_argument("--no-browser", action="store_true", help=t("cli.help_no_browser"))
    v.add_argument("--port", type=int, help=t("cli.help_port"))

    a = sub.add_parser("add", help=t("cli.help_add"), description=t("cli.help_add"), allow_abbrev=False)
    a.add_argument("--apply", action="store_true", help=t("cli.help_apply"))
    a.add_argument("--max", type=int, metavar="N", help=t("cli.help_max"))
    a.add_argument("--playlist", metavar="NAME", help=t("cli.help_playlist"))
    a.set_defaults(interactive=None)

    sub.add_parser("setup", help=t("cli.help_setup"), description=t("cli.help_setup"))
    g = sub.add_parser("login", help=t("cli.help_login"), description=t("cli.help_login"), allow_abbrev=False)
    g.add_argument("--playlist", action="store_true", help=t("cli.help_login_playlist"))
    sub.add_parser("status", help=t("cli.help_status"), description=t("cli.help_status"))
    sub.add_parser("check", help=t("cli.help_check"), description=t("cli.help_check"))
    return p


def _take_lang(argv):
    """--lang may stand anywhere; it is applied before any text is printed and removed from argv."""
    rest, lang = [], None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--lang" and i + 1 < len(argv):
            lang = argv[i + 1]
            i += 2
            continue
        if a.startswith("--lang="):
            lang = a.split("=", 1)[1]
            i += 1
            continue
        rest.append(a)
        i += 1
    return rest, lang


def main(argv=None):
    i18n.utf8_output()
    argv = list(sys.argv[1:] if argv is None else argv)
    argv, lang = _take_lang(argv)
    if lang is not None:
        if lang not in i18n.LANGUAGES:
            print(t("cli.error", message=t("spotify.args_lang")), file=sys.stderr)
            return 2
        i18n.set_language(lang)
        os.environ["TTS_LANG"] = lang
    lead = 2 if argv[:1] == ["--port"] else 1 if argv[:1] and argv[0].startswith("--port=") else 0
    if len(argv) > lead and argv[lead] not in COMMANDS and not argv[lead].startswith("-"):
        argv = [*argv[:lead], "run", *argv[lead:]]  # `tiktok-to-spotify my-export.zip`, also after --port N
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    if getattr(args, "port", 0) is None and args.start_port is not None:
        args.port = args.start_port  # `tiktok-to-spotify --port 8770 review` means the same as `review --port 8770`
    handlers = {"run": cmd_run, "review": cmd_review, "add": cmd_add, "setup": cmd_setup, "login": cmd_login,
                "status": cmd_status, "check": cmd_check, None: cmd_start}
    try:
        return handlers[args.command](args)
    except KeyboardInterrupt:
        print(t("spotify.cancelled"), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

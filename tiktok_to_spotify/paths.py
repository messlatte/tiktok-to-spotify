"""Shared paths and JSON helpers (standard library only).

Folders can be moved with environment variables (the tests do that):
  TTS_DATA_DIR    your data; default see data_dir()
  TTS_STATE_DIR   default: the per-user folder below (holds the Spotify login, never the repository)
  TTS_ENV_FILE    your settings file; default see spotify_add.env_file()

A "checkout" is a source checkout of the project (pyproject.toml and .git next to the package). Only there does the
tool still look at <checkout>/.env and <checkout>/data, so a copy from before the pip install keeps working. Nothing
is ever copied or moved between the places.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = "tiktok-to-spotify"


def checkout_dir():
    """ROOT when this runs from a source checkout (pyproject.toml and .git there; .git is a file in a worktree),
    otherwise None (an installed package)."""
    if (ROOT / "pyproject.toml").is_file() and (ROOT / ".git").exists():
        return ROOT
    return None


def data_dir() -> Path:
    """Your data: TTS_DATA_DIR if set; else <user folder>/data if it exists; else <checkout>/data if this is a checkout
    and it exists; else <user folder>/data (made when something is written)."""
    if os.environ.get("TTS_DATA_DIR"):
        return Path(os.environ["TTS_DATA_DIR"])
    own = user_state_dir() / "data"
    if own.is_dir():
        return own
    checkout = checkout_dir()
    if checkout and (checkout / "data").is_dir():
        return checkout / "data"
    return own


def page_path() -> Path:
    """The generated review page."""
    return data_dir() / "review.html"


def user_state_dir() -> Path:
    """Per-user folder outside the repository: %LOCALAPPDATA% on Windows, ~/Library/Application Support on macOS,
    $XDG_STATE_HOME (or ~/.local/state) elsewhere."""
    if os.environ.get("TTS_STATE_DIR"):
        return Path(os.environ["TTS_STATE_DIR"])
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / APP


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json_atomic(path, data):
    """Write a temp file in the same folder, then replace (never a half-written file)."""
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2))


def write_text_atomic(path, text):
    """Write a temp file in the same folder, then replace (never a half-written file)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise

"""Messages in English and German.

Catalogs live in ``locales/<lang>/<area>.json``; a key is ``"<area>.<name>"`` (``export.read_count`` is the entry
``read_count`` in ``locales/en/export.json``). The same files are read by the Node developer tests (``node/i18n.mjs``) and
embedded into the review page, so every text exists once per language.

A value is a string with ``{name}`` placeholders, or an object ``{"one": ..., "other": ...}`` that is picked by the
``count`` parameter. English is the fallback for a missing German entry.

The language comes from, in this order: ``set_language()`` (the ``--lang`` option), the ``TTS_LANG`` environment
variable, the usual locale variables (``LC_ALL``, ``LC_MESSAGES``, ``LANG``, ``LANGUAGE``), the Windows UI language,
and finally English.
"""
import json
import locale
import os
import sys
from pathlib import Path

from .paths import checkout_dir

LANGUAGES = ("en", "de")
DEFAULT = "en"


def default_command(windows=None, msys=None):
    """How the user starts the tool. Installed with pip: `tiktok-to-spotify`. From a source checkout: its starter
    (README: Install). Texts that name a command use {command}. Git Bash and MSYS on Windows set MSYSTEM: there the sh
    starter works, and the shell would eat a backslash."""
    if checkout_dir() is None:
        return "tiktok-to-spotify"
    windows = os.name == "nt" if windows is None else windows
    msys = bool(os.environ.get("MSYSTEM")) if msys is None else msys
    return ".\\tiktok-to-spotify.cmd" if windows and not msys else "./tiktok-to-spotify"


COMMAND = default_command()
LOCALES = Path(__file__).resolve().parent / "locales"

_catalogs = {}
_current = None


def normalize(tag):
    """Map "de_DE.UTF-8", "de-AT", "German_Germany.1252", "DE" and the like to "de"/"en"; None if neither."""
    if not isinstance(tag, str) or not tag.strip():
        return None
    head = tag.strip().replace("-", "_").split(".")[0].split("_")[0].lower()
    if head in LANGUAGES:
        return head
    if head == "german":
        return "de"
    if head == "english":
        return "en"
    return None


def _windows_ui_language():
    if os.name != "nt":
        return None
    try:
        import ctypes

        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return locale.windows_locale.get(lcid)
    except (AttributeError, OSError):
        return None


def system_language():
    """Best guess for the user's language; "en" when nothing matches."""
    for name in ("TTS_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        lang = normalize(os.environ.get(name))
        if lang:
            return lang
    for part in (os.environ.get("LANGUAGE") or "").split(":"):
        lang = normalize(part)
        if lang:
            return lang
    lang = normalize(_windows_ui_language())
    if lang:
        return lang
    try:
        lang = normalize(locale.getlocale()[0])
    except ValueError:
        lang = None
    return lang or DEFAULT


def set_language(lang):
    """Fix the language for this process ("en" or "de"); None goes back to automatic detection."""
    global _current
    if lang is not None and lang not in LANGUAGES:
        raise ValueError(f"unsupported language: {lang!r} (use one of {', '.join(LANGUAGES)})")
    _current = lang


def language():
    return _current or system_language()


def catalog(lang):
    """All entries of one language as a flat dict {"area.name": value}."""
    if lang not in _catalogs:
        merged = {}
        folder = LOCALES / lang
        for path in sorted(folder.glob("*.json")):
            entries = json.loads(path.read_text(encoding="utf-8"))
            for name, value in entries.items():
                merged[f"{path.stem}.{name}"] = value
        _catalogs[lang] = merged
    return _catalogs[lang]


def subset(lang, prefixes):
    """Entries whose key starts with one of the prefixes (for embedding into the review page)."""
    return {k: v for k, v in catalog(lang).items() if k.startswith(tuple(prefixes))}


def _pick(value, count):
    if isinstance(value, dict):
        return value.get("one") if count == 1 and "one" in value else value.get("other", "")
    return value


def t(key, lang=None, **params):
    """Translated text for key with params filled in. Unknown key: the key itself (visible, never a crash)."""
    lang = lang or language()
    value = catalog(lang).get(key)
    if value is None and lang != DEFAULT:
        value = catalog(DEFAULT).get(key)
    if value is None:
        return key
    template = _pick(value, params.get("count"))
    params.setdefault("command", COMMAND)
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def utf8_output():
    """Without this, printing "→" to a file or pipe fails when Python falls back to cp1252 on Windows."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass  # e.g. StringIO in tests

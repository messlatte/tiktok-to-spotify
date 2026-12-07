"""Read the public Spotify track page for every Spotify id found (no API, no key, no login).

Reads https://open.spotify.com/track/<id> and takes from the meta tags:
  og:title -> title, og:description -> "Artist1, Artist2 · Album · Song · Year",
  music:duration (seconds), og:image (cover).
Cache: <data dir>/spotify/<id>.json. 1 s pause between requests. Resumable. If a page fails, nothing is saved (the next
run tries again); classify.py never treats missing data as "exact".

Usage: [--refetch]   (main(argv) takes the full argv)
"""
import html
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from . import i18n
from .paths import data_dir, read_json, write_json_atomic

PAUSE_SECONDS = 1.0
SPOTIFY_ID_RE = re.compile(r"^[A-Za-z0-9]{22}$")
META_RE = re.compile(r"<meta\s+[^>]*?>", re.IGNORECASE | re.DOTALL)
ATTR_RE = re.compile(r'([a-zA-Z:_-]+)\s*=\s*"([^"]*)"')


def meta_tags(page):
    """All <meta property|name=... content=...> as a dict (first hit wins; repeated tags as a list in the second dict)."""
    tags, all_values = {}, {}
    for m in META_RE.finditer(page):
        attrs = {k.lower(): v for k, v in ATTR_RE.findall(m.group(0))}
        key = attrs.get("property") or attrs.get("name")
        if key and "content" in attrs:
            value = html.unescape(attrs["content"])
            tags.setdefault(key, value)
            all_values.setdefault(key, []).append(value)
    return tags, all_values


def parse_track_page(page, spotify_id):
    """HTML of the track page -> entry. Raises ValueError when there is no og:title."""
    tags, _ = meta_tags(page)
    title = tags.get("og:title")
    if not title:
        raise ValueError(i18n.t("spotify_pages.no_og_title"))
    description = tags.get("og:description", "")
    parts = [p.strip() for p in description.split("·")]
    artists, album, year = [], None, None
    if parts and parts[0]:
        artists = [a.strip() for a in parts[0].split(",") if a.strip()]
    if len(parts) >= 3:
        album = parts[1] or None  # format: Artist · Album · Song · Year (the album can be missing)
    if parts and re.fullmatch(r"\d{4}", parts[-1] or ""):
        year = int(parts[-1])
    duration = tags.get("music:duration")
    return {
        "id": spotify_id,
        "title": title,
        "artists": artists,
        "album": album,
        "year": year,
        "duration_s": int(duration) if duration and duration.isdigit() else None,
        "cover": tags.get("og:image"),
        "description_raw": description,
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


PAGE_URL = "https://open.spotify.com/track/{id}"


def page_url_template():
    """The track page address. Tests may point TTS_SPOTIFY_PAGE_URL at a fake page on this computer (http://127.0.0.1
    only; anything else is ignored). No login or token ever goes to this address."""
    override = os.environ.get("TTS_SPOTIFY_PAGE_URL") or ""
    parts = urllib.parse.urlsplit(override)
    if override and parts.scheme == "http" and parts.hostname == "127.0.0.1" and "{id}" in override:
        return override
    return PAGE_URL


def fetch_page(spotify_id):
    req = urllib.request.Request(
        page_url_template().replace("{id}", spotify_id),
        headers={"Accept-Language": "en", "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) tiktok-to-spotify"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def collect_ids(data):
    ids = []
    for entry in sorted((data / "tiktok").glob("*.json")):
        d = read_json(entry, {})
        for sid in d.get("spotify_ids") or []:
            if SPOTIFY_ID_RE.fullmatch(sid) and sid not in ids:
                ids.append(sid)
    return ids


def main(argv):
    data = data_dir()
    refetch = "--refetch" in argv
    ids = collect_ids(data)
    target = data / "spotify"
    target.mkdir(parents=True, exist_ok=True)
    pending = [i for i in ids if refetch or not (target / f"{i}.json").exists()]
    print(i18n.t("spotify_pages.found", ids=len(ids), pending=len(pending)))
    failed = 0
    for n, sid in enumerate(pending):
        if n > 0:
            time.sleep(PAUSE_SECONDS)
        try:
            entry = parse_track_page(fetch_page(sid), sid)
        except (urllib.error.URLError, OSError, ValueError) as e:
            failed += 1
            print(i18n.t("spotify_pages.not_loadable", id=sid, error=e))
            continue
        write_json_atomic(target / f"{sid}.json", entry)
        print(i18n.t("spotify_pages.loaded", id=sid, title=entry["title"], artists=", ".join(entry["artists"]),
                     album=entry["album"], year=entry["year"]))
    if failed:
        print(i18n.t("spotify_pages.warning_failed", count=failed))
    return 0


if __name__ == "__main__":
    i18n.utf8_output()
    sys.exit(main(sys.argv))

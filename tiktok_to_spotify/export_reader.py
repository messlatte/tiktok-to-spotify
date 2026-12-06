"""TikTok data export (.zip, folder or JSON) -> <data dir>/favorites.json.

The logic for finding the "FavoriteSoundList" and the regex for the sound id come from SoundCache
(MIT, https://github.com/lelanddutcher/SoundCache, src/sound_vault/importers/tiktok_archive.py), rewritten and
adapted here. License notice: THIRD_PARTY.md.

Usage: <export.zip | folder | file.json>   (main(argv) takes the full argv: argv[0] is the program name)
Output: favorites.json = [{music_id, link, date}], without duplicates, newest first.
"""
import json
import re
import sys
import zipfile
from pathlib import Path

from . import i18n
from .paths import data_dir, write_json_atomic

# Regex as in SoundCache; addition at the end (lookahead): the id must be the whole run of digits up to the end of the
# link. Without it "song-2-7123456" wrongly yields "2", because the slug is only consumed up to the first digit.
MUSIC_ID_RE = re.compile(
    r"(?:/music/|music[-/]|share/music/)(?:[^/?#\s]*?-)?([0-9]+)(?:\.html)?(?=$|[/?#&\s])",
    re.IGNORECASE,
)


def music_id_from_link(link):
    if not isinstance(link, str):
        return None
    m = MUSIC_ID_RE.search(link)
    return m.group(1) if m else None


def find_favorite_list(node, depth=0):
    """Known shapes first, otherwise a recursive search for 'FavoriteSoundList'."""
    if not isinstance(node, dict) or depth > 10:
        return None
    direct = []
    for top in ("Likes and Favorites", "Activity"):
        if isinstance(node.get(top), dict):
            direct.append(node[top].get("Favorite Sounds"))
    direct += [node.get("Favorite Sounds"), node.get("FavoriteSounds"), node]
    for candidate in direct:
        if isinstance(candidate, dict) and isinstance(candidate.get("FavoriteSoundList"), list):
            return candidate["FavoriteSoundList"]
    for child in node.values():
        found = find_favorite_list(child, depth + 1)
        if found is not None:
            return found
    return None


def _candidate_json(source: Path):
    """Yields (name, bytes) of all JSON files of the source, user_data* first."""
    if source.is_dir():
        files = [p for p in source.rglob("*.json") if p.is_file()]
        files.sort(key=lambda p: (not p.name.lower().startswith("user_data"), str(p)))
        for p in files:
            yield str(p), p.read_bytes()
    elif source.suffix.lower() == ".zip":
        with zipfile.ZipFile(source) as z:  # nothing is extracted, only read in memory
            names = [n for n in z.namelist() if n.lower().endswith(".json") and not n.endswith("/")]
            names.sort(key=lambda n: (not Path(n).name.lower().startswith("user_data"), n))
            for n in names:
                yield n, z.read(n)
    else:
        yield str(source), source.read_bytes()


def read_export(source):
    """Returns (favorites, without_id). Raises ValueError when no FavoriteSoundList is found."""
    source = Path(source)
    if not source.exists():
        raise ValueError(i18n.t("export.path_not_found", path=source))
    entries = None
    for name, raw in _candidate_json(source):
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            continue
        entries = find_favorite_list(data)
        if entries is not None:
            break
    if entries is None:
        raise ValueError(i18n.t("export.no_list"))

    best = {}
    without_id = 0
    for entry in entries:
        if not isinstance(entry, dict):
            without_id += 1
            continue
        link = entry.get("Link") or entry.get("link") or ""
        date = entry.get("Date") or entry.get("date") or ""
        mid = music_id_from_link(link)
        if not mid:
            without_id += 1
            continue
        old = best.get(mid)
        if old is None or str(date) > str(old["date"]):
            best[mid] = {"music_id": mid, "link": link, "date": date}
    favorites = sorted(best.values(), key=lambda e: str(e["date"]), reverse=True)
    return favorites, without_id


def main(argv):
    if len(argv) != 2:
        print(i18n.t("export.usage"), file=sys.stderr)
        return 1
    try:
        favorites, without_id = read_export(argv[1])
    except (ValueError, zipfile.BadZipFile, OSError) as e:
        print(i18n.t("export.error", message=e), file=sys.stderr)
        return 1
    target = data_dir() / "favorites.json"
    write_json_atomic(target, favorites)
    print(i18n.t("export.read_count", count=len(favorites), path=target))
    if without_id:
        print(i18n.t("export.skipped_without_id", count=without_id))
    return 0


if __name__ == "__main__":
    i18n.utf8_output()
    sys.exit(main(sys.argv))

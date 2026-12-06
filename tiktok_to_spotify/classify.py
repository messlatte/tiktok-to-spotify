"""Classify each favorite: exact / check / unknown / unavailable -> <data dir>/classification.json.

Rules (set by the project owner):
- Titles must be EQUAL after normalization, including every version note (sped up, remix incl. remixer, edit,
  remaster ...). When in doubt it is NOT equal.
- At least one artist name must appear on both sides.
- exact: original == false AND Spotify id present AND titles equal AND artists overlap. Otherwise never automatic.

Each reason is {"code", "params"}; the text comes from the catalog entry ``reason.<code>`` (shown by the review page).

Usage: no arguments (main(argv) ignores argv)
"""
import re
import sys
import unicodedata
import urllib.parse

from . import i18n
from .paths import data_dir, read_json, write_json_atomic

CATEGORIES = ("exact", "check", "unknown", "unavailable")

# Words that point to a different version. If such a word sits inside a feat/with bracket, the bracket is NOT removed
# (e.g. "(with You Remix)"), so two different versions never become equal by accident.
VERSION_WORDS = re.compile(
    r"remix|edit|version|mix\b|vip|sped|slowed|reverb|nightcore|extended|acoustic|live|instrumental|remaster|mashup|bootleg|cover|flip|rework",
)
FEAT_BRACKET = re.compile(r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring|with)\s+([^\)\]]*)[\)\]]")
FEAT_END = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*?(?=\s+-\s+|\s*[\(\[]|$)")
GENERIC = re.compile(r"\b(?:original sound|sonido original|som original|originalton|son original|suono originale)\b")

QUOTES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "ʼ": "'", "´": "'", "`": "'",
                        "“": '"', "”": '"', "„": '"', "‟": '"'})


def _base(text):
    return unicodedata.normalize("NFKC", text or "").lower().translate(QUOTES)


def _replace_bracket(m):
    return m.group(0) if VERSION_WORDS.search(m.group(1)) else " "


def normalize_title(title):
    """Lowercase, NFKC, straight quotes, feat parts removed, punctuation removed. Version notes stay."""
    s = _base(title)
    s = FEAT_BRACKET.sub(_replace_bracket, s)
    s = FEAT_END.sub(" ", s)
    s = s.replace("&", " and ")
    s = re.sub(r"['\".]", "", s)  # apostrophe and dot vanish: don't = dont, mr. = mr
    s = "".join(c if (c.isalnum() or c.isspace()) else " " for c in s)  # brackets, hyphens etc. only separate
    return re.sub(r"\s+", " ", s).strip()


ARTIST_SEPARATOR = re.compile(r"\s*(?:,|&|/|\bfeat\.?(?=\s)|\bft\.?(?=\s))\s*|\s+(?:x|×|and|und)\s+")


def normalize_name(name):
    s = re.sub(r"['\".]", "", _base(name))
    s = "".join(c if (c.isalnum() or c.isspace()) else " " for c in s)
    return re.sub(r"\s+", " ", s).strip()


def split_artists(text):
    if isinstance(text, (list, tuple)):
        parts = []
        for t in text:
            parts.extend(split_artists(t))
        return parts
    names = (normalize_name(t) for t in ARTIST_SEPARATOR.split(_base(text)))
    return [n for n in names if n]


def shared_artists(tiktok_author, spotify_artists):
    a, b = set(split_artists(tiktok_author)), set(split_artists(spotify_artists))
    return sorted(a & b)


def search_url(title, author):
    text = GENERIC.sub(" ", _base(title))
    text = re.sub(r"\s+", " ", re.sub(r"^[\s\-–]+|[\s\-–]+$", "", text)).strip()
    query = " ".join(x for x in (text, (author or "").strip()) if x)
    return "https://open.spotify.com/search/" + urllib.parse.quote(query, safe="")


def _reason(code, **params):
    return {"code": code, "params": params}


def classify_one(favorite, tiktok, spotify_cache):
    """favorite: {music_id, link, date}; tiktok: content of <data dir>/tiktok/<id>.json or None;
    spotify_cache: dict spotify_id -> entry from <data dir>/spotify/."""
    out = {"music_id": favorite["music_id"], "link": favorite.get("link"), "date": favorite.get("date"),
           "category": None, "reason": None, "tiktok": None, "candidate": None, "other_spotify_ids": [],
           "search_url": None, "comparison": None}

    if not tiktok or tiktok.get("error") or not tiktok.get("id"):
        out["category"] = "unavailable"
        # an entry with an error field is a failed lookup; no entry at all means "not fetched yet"
        out["reason"] = _reason("tiktok_missing" if (tiktok or {}).get("error") else "not_fetched")
        return out
    if not isinstance(tiktok.get("original"), bool):
        out["category"] = "unavailable"
        out["reason"] = _reason("no_original_flag")
        return out

    title, author, original = tiktok.get("title") or "", tiktok.get("authorName") or "", tiktok["original"]
    out["tiktok"] = {k: tiktok.get(k) for k in ("id", "title", "authorName", "album", "original", "duration", "cover", "cover_file", "audio_file")}
    spotify_ids = [s for s in (tiktok.get("spotify_ids") or []) if s]

    if spotify_ids:
        sid = spotify_ids[0]
        out["other_spotify_ids"] = spotify_ids[1:]
        sp = spotify_cache.get(sid)
        out["candidate"] = {"spotify_id": sid, "title": (sp or {}).get("title"), "artists": (sp or {}).get("artists") or [],
                            "album": (sp or {}).get("album"), "year": (sp or {}).get("year"), "cover": (sp or {}).get("cover"),
                            "duration_s": (sp or {}).get("duration_s"), "has_data": sp is not None}

    if original:
        if not spotify_ids:
            out["category"] = "unknown"
            out["reason"] = _reason("upload_no_song")
            out["search_url"] = search_url(title, author)
            return out
        out["category"] = "check"
        out["reason"] = _reason("upload_mapped")
        return out

    # official sound
    if not spotify_ids:
        out["category"] = "check"
        out["reason"] = _reason("official_no_mapping")
        out["search_url"] = search_url(title, author)
        return out

    k = out["candidate"]
    if not k["has_data"]:
        out["category"] = "check"
        out["reason"] = _reason("spotify_data_missing")
        return out
    t_tik, t_spo = normalize_title(title), normalize_title(k["title"])
    shared = shared_artists(author, k["artists"])
    title_equal = bool(t_tik) and t_tik == t_spo
    out["comparison"] = {"title_tiktok_normalized": t_tik, "title_spotify_normalized": t_spo, "title_equal": title_equal,
                         "shared_artists": shared}
    if title_equal and shared:
        out["category"] = "exact"
        out["reason"] = _reason("exact_match")
        return out
    out["category"] = "check"
    artists_text = ", ".join(k["artists"])
    if not title_equal and not shared:
        out["reason"] = _reason("official_both_differ", tiktok_title=title, spotify_title=k["title"],
                                tiktok_artist=author, spotify_artists=artists_text)
    elif not title_equal:
        out["reason"] = _reason("official_title_differs", tiktok_title=title, spotify_title=k["title"])
    else:
        out["reason"] = _reason("official_artist_differs", tiktok_artist=author, spotify_artists=artists_text)
    return out


def main(argv=None):
    data = data_dir()
    favorites = read_json(data / "favorites.json")
    if favorites is None:
        print(i18n.t("classify.favorites_missing"), file=sys.stderr)
        return 1
    spotify_cache = {p.stem: read_json(p) for p in (data / "spotify").glob("*.json")} if (data / "spotify").exists() else {}
    result = []
    for f in favorites:
        result.append(classify_one(f, read_json(data / "tiktok" / f"{f['music_id']}.json"), spotify_cache))
    write_json_atomic(data / "classification.json", result)
    counts = {k: sum(1 for e in result if e["category"] == k) for k in CATEGORIES}
    print(i18n.t("classify.summary", total=len(result), **counts))
    return 0


if __name__ == "__main__":
    i18n.utf8_output()
    sys.exit(main(sys.argv))

"""Generates the synthetic test fixtures (fictional sound ids, titles, artists, uploaders, Spotify ids).

Nothing here comes from a real account: every id, title and name is made up.
Usage: python tests/fixtures/make_fixtures.py

Writes next to this file:
  export_likes_and_favorites.json   current export shape ("Likes and Favorites")
  export_activity_alt.json          older export shape ("Activity")
  export_flat.json                  flat list, with a duplicate (newer date) and a link without a sound id
  export.zip                        decoy json + user_data_tiktok.json
  cache/tiktok/<id>.json            cached TikTok metadata (the shape tiktok_metadata.mjs writes)
  cache/spotify/<id>.json           cached Spotify track pages (the shape spotify_pages.py writes)
"""
import json
import re
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Fictional 19-digit sound ids. 101 = official sound (exact); 102-104 = own uploads that TikTok maps to a Spotify
# song (check); 105-107 = own uploads without a mapping (unknown).
SOUND_IDS = [f"7000000000000000{n}" for n in range(101, 108)]
OFFICIAL, MAPPED, UNMAPPED = SOUND_IDS[0], SOUND_IDS[1:4], SOUND_IDS[4:]

# Fictional 22-character Spotify ids (letters and digits), one per cached Spotify page.
SPOTIFY_IDS = ["4fKq9ZtW2xLmB7RcYh1NdE", "0BvTn3JsU8aPyQw6GzXeKo", "6mHcR1dYpLz5VtF9uAiSjW", "2xEoN7bQkG4WyDs8CrJh3M"]
assert all(re.fullmatch(r"[A-Za-z0-9]{22}", s) for s in SPOTIFY_IDS)


def share(i):
    return f"https://www.tiktokv.com/share/music/{i}.html"


def slug(i, s="original-sound"):
    return f"https://www.tiktok.com/music/{s}-{i}"


def favorite_list(style, extra=False):
    out = []
    for n, i in enumerate(SOUND_IDS):
        link = share(i) if (n % 2 == 0) == (style == "a") else slug(i)
        out.append({"Date": f"2025-0{(n % 9) + 1}-1{n} 12:00:00", "Link": link})
    if extra:
        out.append({"Date": "2025-12-01 10:00:00", "Link": slug(SOUND_IDS[0], "night-drive")})  # duplicate, newer date
        out.append({"Date": "2025-12-02 10:00:00", "Link": "https://www.tiktok.com/@someone"})  # no sound id
    return out


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def tiktok_entry(sound_id, title, author, original, spotify_ids):
    """Shape of tiktok/<id>.json; signed URLs and the fetch time are left out, as they differ on every run."""
    return {
        "id": sound_id,
        "title": title,
        "authorName": author,
        "album": None,
        "original": original,
        "is_commerce_music": not original,
        "duration": 30,
        "playUrl": None,
        "cover": None,
        "spotify_ids": spotify_ids,
        "apple_ids": [],
        "audio_check": {"status": 200, "type": "audio/mpeg", "public": True},
        "audio_file": None,
        "cover_file": None,
    }


def spotify_entry(spotify_id, title, artists, album, year, duration_s):
    return {
        "id": spotify_id,
        "title": title,
        "artists": artists,
        "album": album,
        "year": year,
        "duration_s": duration_s,
        "cover": f"https://example.invalid/cover/{spotify_id}.jpg",
        "description_raw": f"{', '.join(artists)} · {album} · Song · {year}",
    }


def make_exports():
    write(HERE / "export_likes_and_favorites.json",
          {"Likes and Favorites": {"Favorite Sounds": {"FavoriteSoundList": favorite_list("a")}}})
    write(HERE / "export_activity_alt.json",
          {"Activity": {"Favorite Sounds": {"FavoriteSoundList": favorite_list("b")}}})
    write(HERE / "export_flat.json", {"Favorite Sounds": {"FavoriteSoundList": favorite_list("a", True)}})
    with zipfile.ZipFile(HERE / "export.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Other/note.json", json.dumps({"hello": 1}))
        z.writestr("user_data_tiktok.json",
                   json.dumps({"Likes and Favorites": {"Favorite Sounds": {"FavoriteSoundList": favorite_list("b")}}}))


def make_cache():
    a, b, c, d = SPOTIFY_IDS
    tiktok = [
        # official sound: "(feat. X)" in the TikTok title and "A & B" as author must still match the Spotify song
        tiktok_entry(OFFICIAL, "Neon Harbor (feat. Mira Voss)", "Kenji Arlo & Mira Voss", False, [a]),
        # own uploads that TikTok maps to a Spotify song
        tiktok_entry(MAPPED[0], "Midnight Drive - sped up", "luna_beats", True, [b]),
        tiktok_entry(MAPPED[1], "Glass Rivers (slowed + reverb)", "northwind.clips", True, [c]),
        tiktok_entry(MAPPED[2], "Paper Planes edit", "echo.lane", True, [d]),
        # own uploads without a mapping: generic titles in English, Portuguese and Spanish
        tiktok_entry(UNMAPPED[0], "original sound", "quietfern", True, []),
        tiktok_entry(UNMAPPED[1], "som original", "bruno.mp3", True, []),
        tiktok_entry(UNMAPPED[2], "sonido original - rafa_vlogs", "rafa_vlogs", True, []),
    ]
    for e in tiktok:
        write(HERE / "cache" / "tiktok" / f"{e['id']}.json", e)
    spotify = [
        spotify_entry(a, "Neon Harbor", ["Kenji Arlo", "Mira Voss"], "Harbor Lights", 2021, 187),
        spotify_entry(b, "Midnight Drive", ["Sunny Brook"], "After Hours", 2022, 176),
        spotify_entry(c, "Glass Rivers", ["Ola Finch"], "Rivers", 2020, 203),
        spotify_entry(d, "Paper Planes", ["The Lantern Club"], "Folded", 2019, 168),
    ]
    for e in spotify:
        write(HERE / "cache" / "spotify" / f"{e['id']}.json", e)


if __name__ == "__main__":
    make_exports()
    make_cache()
    print("Fixtures written to", HERE)

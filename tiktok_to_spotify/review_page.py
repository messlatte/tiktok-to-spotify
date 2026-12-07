"""Builds the review page <data>/review.html from <data>/classification.json (one file, no external CSS/JS).

Layout (design direction B, "one at a time", 2026-12-07): a sidebar with the four counts (also the section links), the
"Your call" groups and the volume; the main area shows ONE sound to decide at a time (TikTok clip left, Spotify
suggestion right, Undo · Skip · Add · Other song…, keys A / S / Z / arrows / Space). The exact matches, the sounds
without a song and the unavailable ones are lists. The current view sits in the address (#same/3, #exact, ...), so a
reload opens the same sound. On a phone the sidebar becomes a sheet behind a picker button.

The server renders every sound into the page (it reads fine without JavaScript: then everything is shown one below
the other); the client code only shows and hides. Decisions go by fetch to review_server.py (<data>/decisions.json).

Texts: the server-side HTML carries the English text plus data-i18n / data-i18n-params / data-i18n-attr, so it reads
fine without JavaScript. Both catalogs (page.*, reason.*) are embedded as JSON; the small client code picks the
language (localStorage "tts_lang", else navigator.languages, else English) and re-renders every data-i18n node with
textContent. User data (titles, names) is never translated and never inserted as HTML.

Usage: python -m tiktok_to_spotify.review_page
"""
import html
import json
import re
import sys
import zlib
from collections import Counter

from .classify import normalize_title, shared_artists
from .i18n import COMMAND, LANGUAGES, subset, t
from .paths import data_dir, page_path, read_json, write_text_atomic

e = html.escape

# Order of the review list (2026-12-06, real run: 625 cards): the probably identical versions first.
# Only sorting and headings; what is added automatically is decided by classify.py alone.
# Title and explanation of each group: catalog keys page.group_<key>_title / page.group_<key>_text.
GROUPS = ("same", "artist_upload", "same_title", "recognized", "other_version", "no_suggestion", "in_playlist")
VERSION_WORD = re.compile(r"\b(?:remix|edit|version|mix|vip|sped|slowed|reverb|nightcore|extended|acoustic|live|instrumental|"
                          r"remaster(?:ed)?|mashup|bootleg|cover|flip|rework|snippet)\b")
# "original sound" in the languages found in the export of 2026-12-06 (and a few obvious more)
GENERIC_WIDE = re.compile(r"original sound|sonido original|som original|originalton|son original|suono originale|"
                          r"оригинальный звук|оригінальний звук|origineel geluid|orijinal ses|dźwięk oryginalny|"
                          r"suara asli|âm thanh gốc|originalljud|originallyd|původní zvuk|eredeti hang|原声|オリジナル楽曲|"
                          r"오리지널 사운드|الصوت الأصلي|เสียงต้นฉบับ")
CATEGORIES = ("exact", "check", "unknown", "unavailable")
# Texts that name where the songs go (SAVE_TO: liked, playlist, show). For these targets the key "<key>_<target>"
# replaces "<key>", server-side and in the embedded catalogs, so the client code keeps using the base keys. The
# group key "in_playlist" stays the same for every target (it means: already where the songs go).
TARGET_TEXTS = {
    "liked": ("page.exact_added_title", "page.exact_added_text", "page.exact_in_playlist",
              "page.group_in_playlist_title", "page.group_in_playlist_text", "page.footer_after"),
    "show": ("page.exact_auto_title", "page.status_will_add", "page.status_will_add_pasted", "page.footer_intro",
             "page.done_intro", "page.footer_after", "web.review_add",
             # our own buttons only put a song on the list; they must not read like Spotify's "Save on Spotify"
             "page.btn_add", "page.btn_paste", "page.btn_add_after_all"),
}
_variant = {}  # base key -> key for the current target, only while build_page runs
# The page carries <meta name="tts-token" content="{{TTS_TOKEN}}">; review_server.py puts its random token there when it
# sends the page, and the page sends it back with every POST. The file on disk never holds the token.
TOKEN_PLACEHOLDER = "{{TTS_TOKEN}}"


def group_of(item, added):
    k = item.get("candidate")
    if not k or not k.get("spotify_id") or k.get("has_data") is False:
        return "no_suggestion"
    if k["spotify_id"] in added:
        return "in_playlist"
    tt = item.get("tiktok") or {}
    title, spotify_title = tt.get("title") or "", k.get("title") or ""
    if tt.get("original") is False:  # official sound: same title means only the artist was spelled differently
        return "same" if (item.get("comparison") or {}).get("title_equal") else "other_version"
    if VERSION_WORD.search(title.lower()) and not VERSION_WORD.search(spotify_title.lower()):
        return "other_version"
    if shared_artists(tt.get("authorName") or "", k.get("artists") or []):
        return "artist_upload"
    normalized = normalize_title(title)
    if normalized and normalized == normalize_title(spotify_title):
        return "same_title"
    return "recognized"


def keep_same_together(items):
    """Stable order, but cards with the same Spotify suggestion directly one after the other."""
    first = {}
    for i, x in enumerate(items):
        first.setdefault((x.get("candidate") or {}).get("spotify_id") or f"#{i}", i)
    return [x for _, x in sorted(enumerate(items), key=lambda p: (
        first[(p[1].get("candidate") or {}).get("spotify_id") or f"#{p[0]}"], p[0]))]


def is_generic(item):
    title = ((item.get("tiktok") or {}).get("title") or "").strip().lower()
    return not title or bool(GENERIC_WIDE.search(title))


# Own line icons (24 x 24, stroke = currentColor); no icon font, no SF Symbols, no brand logos.
ICONS = {
    "play": '<path d="M8 5.2v13.6L19 12z" fill="currentColor" stroke="none"/>',
    "pause": '<rect x="6.5" y="5" width="4" height="14" rx="1" fill="currentColor" stroke="none"/>'
             '<rect x="13.5" y="5" width="4" height="14" rx="1" fill="currentColor" stroke="none"/>',
    "note": '<path d="M9 18V6l10-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>',
    "ext": '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.6v.2"/>',
    "chevL": '<path d="M15 5l-7 7 7 7"/>', "chevR": '<path d="M9 5l7 7-7 7"/>', "chevD": '<path d="M6 9l6 6 6-6"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "checkC": '<circle cx="12" cy="12" r="9"/><path d="M8 12.3l2.8 2.8L16.2 9.4"/>',
    "skip": '<path d="M7 7l10 10M17 7L7 17"/>', "plus": '<path d="M12 5v14M5 12h14"/>',
    "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
    "warn": '<path d="M12 3.8l9 15.7H3z"/><path d="M12 10v4.2M12 16.9v.2"/>',
    "alert": '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.3v.2"/>',
    "speaker": '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>',
    "two": '<rect x="3" y="8" width="11" height="11" rx="2"/><path d="M8 4h10a2 2 0 0 1 2 2v10"/>',
    "home": '<path d="M4 11.5L12 4.5l8 7"/><path d="M6.5 10v9.5h11V10"/>',
    "upload": '<path d="M12 15V4.5M7.5 9L12 4.5 16.5 9"/><path d="M4.5 15v3.5a1 1 0 0 0 1 1h13a1 1 0 0 0 1-1V15"/>',
    "copy": '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5V5.5a1 1 0 0 0-1-1h-9a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h3"/>',
}


def icon(name, cls=""):
    c = f' class="{cls}"' if cls else ""
    return (f'<svg{c} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true" focusable="false">{ICONS[name]}</svg>')


# Tokens of design direction B: one accent (indigo) for actions and selection; green only for "will be added" /
# "in the playlist", red only for the server banner, amber only for the Spotify hint. 4/8 px grid, tap targets >= 44 px.
CSS = """
:root{--bg:#F5F5F7;--surface:#FFFFFF;--side:#ECECEF;--fill:#E5E5EA;--text:#1C1C1E;--text2:#5B5B63;--sep:rgba(0,0,0,.09);
--accent:#4A55C9;--on-accent:#FFFFFF;--accent-soft:rgba(74,85,201,.11);--accent-text:#3F49B8;
--ok:#17663A;--ok-soft:rgba(23,102,58,.10);--warn:#8A5200;--warn-soft:#FFF4E2;--err:#B42318;--err-soft:#FDEDEB;
--shadow:0 1px 2px rgba(0,0,0,.05),0 6px 20px rgba(0,0,0,.05);--glass:rgba(245,245,247,.9);--glass2:rgba(255,255,255,.92);
--kbd-acc:rgba(0,0,0,.2);--cover-s:30%;--cover-l1:50%;--cover-l2:74%}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--surface:#1E1E21;--side:#19191C;--fill:#2C2C30;--text:#F2F2F4;
--text2:#A6A6AF;--sep:rgba(255,255,255,.09);--accent:#8E97F5;--on-accent:#15173A;--accent-soft:rgba(142,151,245,.16);
--accent-text:#AEB4FF;--ok:#62CC8A;--ok-soft:rgba(98,204,138,.13);--warn:#F2B661;--warn-soft:#2A2216;--err:#FF8F85;
--err-soft:#311C1A;--shadow:none;--glass:rgba(20,20,22,.9);--glass2:rgba(30,30,33,.94);--kbd-acc:rgba(255,255,255,.3);
--cover-s:22%;--cover-l1:34%;--cover-l2:52%}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}
button,input{font:inherit;color:inherit}
button{cursor:pointer}
button:disabled{opacity:.45;cursor:default}
a{color:var(--accent-text);text-decoration:none}
a:hover{text-decoration:underline}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
svg{flex:none}
[hidden]{display:none!important}
.vh{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.muted{color:var(--text2);font-size:14px;margin:0}
code{font:13px/1.4 ui-monospace,"Cascadia Mono",Consolas,monospace;background:var(--fill);padding:2px 6px;border-radius:6px;overflow-wrap:anywhere}
kbd{display:inline-grid;place-items:center;min-width:22px;height:22px;padding:0 6px;border-radius:6px;font:600 13px/1 system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--surface);color:var(--text2);border:1px solid var(--sep)}
.app{display:grid;grid-template-columns:288px minmax(0,1fr);min-height:100vh;background:linear-gradient(to right,var(--side) 287px,var(--sep) 287px 288px,transparent 288px)}
/* sidebar */
.side{position:sticky;top:0;height:100vh;overflow:auto;background:var(--side);border-right:1px solid var(--sep);padding:24px 12px 16px;display:flex;flex-direction:column;gap:20px}
.sheet-head{display:none}
.brand{padding:0 8px}
.brand h1{margin:0;font-size:20px;line-height:26px;font-weight:700;letter-spacing:-.01em}
.brand .muted{margin-top:4px;font-size:13px;line-height:18px}
.tiles{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.tile{display:flex;flex-direction:column;align-items:flex-start;gap:2px;padding:10px 12px;min-height:64px;border-radius:12px;background:var(--surface);border:1px solid var(--sep);color:var(--text)}
.tile:hover{text-decoration:none;border-color:var(--text2)}
.tile b{font-size:20px;line-height:24px;font-weight:650;font-variant-numeric:tabular-nums}
.tile span{font-size:13px;line-height:17px;color:var(--text2)}
.tile[aria-current="true"]{border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
.navh{display:flex;align-items:center;justify-content:space-between;padding:0 10px 4px;font-size:13px;font-weight:600;color:var(--text2)}
.groups{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:2px}
.grp{display:flex;align-items:center;gap:10px;min-height:44px;padding:8px 10px;border-radius:10px;color:var(--text);font-size:14px;line-height:18px}
.grp:hover{background:var(--fill);text-decoration:none}
.grp[aria-current="true"]{background:var(--accent-soft);font-weight:600}
.grp .gname{min-width:0;overflow-wrap:anywhere}
.grp .n{margin-left:auto;padding-left:8px;font-size:13px;color:var(--text2);font-variant-numeric:tabular-nums;font-weight:400}
.ring{width:18px;height:18px;flex:none;border-radius:50%;background:conic-gradient(var(--accent) calc(var(--p)*1%),var(--fill) 0);-webkit-mask:radial-gradient(circle,transparent 5.5px,#000 6px);mask:radial-gradient(circle,transparent 5.5px,#000 6px)}
.tick{display:inline-flex;flex:none;color:var(--accent-text)}
.tick svg{width:18px;height:18px}
.side-foot{margin-top:auto;display:flex;flex-direction:column;gap:8px;padding:12px 8px 0;border-top:1px solid var(--sep)}
.volume{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--text2)}
.volume label{white-space:nowrap}
.volume input{flex:1;min-width:0;height:44px;margin:0;accent-color:var(--accent)}
.volume output{min-width:44px;text-align:right;font-variant-numeric:tabular-nums}
.foot-row{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13px;color:var(--text2)}
.lang-switch{display:inline-flex;padding:2px;border-radius:12px;background:var(--fill)}
.lang-switch button{min-width:44px;min-height:44px;border:0;border-radius:10px;background:transparent;font-size:13px;font-weight:600;color:var(--text2)}
.lang-switch button[aria-pressed="true"]{background:var(--surface);color:var(--text);box-shadow:0 1px 2px rgba(0,0,0,.12)}
/* main */
.col{min-width:0;display:flex;flex-direction:column}
.top{display:none}
.main{flex:1;min-width:0;padding:28px 40px 32px;display:flex;flex-direction:column}
.wrap{width:100%;max-width:960px;margin:0 auto;flex:1;display:flex;flex-direction:column}
.banner{display:flex;gap:12px;align-items:flex-start;padding:12px 16px;margin-bottom:20px;border-radius:12px;background:var(--err-soft);border:1px solid var(--err);color:var(--text)}
.banner svg{width:20px;height:20px;color:var(--err);margin-top:1px}
.vhead{display:flex;align-items:flex-end;gap:16px}
.vtext{min-width:0}
.eyebrow{font-size:13px;font-weight:600;color:var(--text2)}
.title{display:flex;align-items:center;gap:2px;margin:2px 0 0;font-size:26px;line-height:32px;font-weight:700;letter-spacing:-.015em;overflow-wrap:anywhere}
.title .pos{font-weight:400;color:var(--text2);white-space:nowrap}
#head-nav{margin-left:auto}
.info{width:44px;height:44px;flex:none;border:0;border-radius:50%;background:transparent;color:var(--text2);display:inline-grid;place-items:center}
.info:hover,.info[aria-expanded="true"]{background:var(--fill);color:var(--text)}
.info svg{width:20px;height:20px}
.nav{display:flex;align-items:center;gap:8px}
.icon-btn{width:44px;height:44px;flex:none;border:0;border-radius:12px;background:var(--fill);color:var(--text);display:grid;place-items:center}
.icon-btn svg{width:20px;height:20px}
.explain{margin:8px 0 0;max-width:68ch;color:var(--text2)}
.explain p{margin:0 0 6px}
.progress{margin-top:16px;display:flex;align-items:center;gap:12px;font-size:13px;color:var(--text2);font-variant-numeric:tabular-nums}
.progress .count{white-space:nowrap}
.progress b{font-weight:400}
.bar{flex:1;height:4px;border-radius:2px;background:var(--fill);overflow:hidden}
.bar i{display:block;height:100%;width:0;background:var(--accent);border-radius:2px}
.view-title{margin:24px 0 8px;font-size:20px}
.view-title small{display:block;font-size:13px;font-weight:600;color:var(--text2)}
.js .view-title{display:none}
.js .view{display:none}
.js .view.on{display:block}
.js .queue article.card{display:none}
.js .queue article.card.current{display:block}
.js body[data-view=done] footer.end{display:none}
/* one sound */
.compare{margin-top:24px;display:grid;grid-template-columns:1fr;gap:16px;align-items:start}
@media (min-width:1060px){.compare{grid-template-columns:1fr 1fr}}
.panel{min-width:0;display:flex;flex-direction:column;gap:16px;padding:16px 20px 20px;background:var(--surface);border:1px solid var(--sep);border-radius:18px;box-shadow:var(--shadow)}
.plabel{display:flex;align-items:center;flex-wrap:wrap;gap:4px 8px;min-height:44px;margin-bottom:-8px;font-size:13px;font-weight:600;color:var(--text2)}
.plabel .link{margin-left:auto}
.badge{display:inline-flex;align-items:center;height:22px;padding:0 8px;border-radius:11px;background:var(--fill);font-size:13px;font-weight:500;color:var(--text2)}
.head{display:flex;align-items:center;gap:16px;min-width:0}
.cover{position:relative;overflow:hidden;width:88px;height:88px;flex:none;border-radius:12px;display:grid;place-items:center;background:linear-gradient(135deg,hsl(var(--h) var(--cover-s) var(--cover-l1)),hsl(calc(var(--h) + 40) var(--cover-s) var(--cover-l2)))}
.cover svg{width:30px;height:30px;color:#fff;opacity:.6}
.cover img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.cover.empty{background:var(--fill);border:1.5px dashed var(--text2)}
.cover.empty svg{color:var(--text2)}
.mt{min-width:0}
.mt h3{margin:0;font-size:20px;line-height:26px;font-weight:650;letter-spacing:-.01em;overflow-wrap:anywhere}
.mt p{margin:4px 0 0;color:var(--text2);overflow-wrap:anywhere}
.player{display:flex;align-items:center;gap:16px}
.play{width:56px;height:56px;flex:none;border:0;border-radius:50%;background:var(--accent-soft);color:var(--accent-text);display:grid;place-items:center}
.play:hover,.play.on{background:var(--accent);color:var(--on-accent)}
.play svg{width:22px;height:22px}
.play .i-pause,.play.on .i-play{display:none}
.play.on .i-pause{display:block}
.play.small{width:44px;height:44px}
.play.small svg{width:18px;height:18px}
.track{flex:1;min-width:0;display:flex;flex-direction:column}
.seek{width:100%;height:44px;margin:0;accent-color:var(--accent)}
.times{display:flex;justify-content:space-between;margin-top:-8px;font-size:13px;color:var(--text2);font-variant-numeric:tabular-nums}
.link{display:inline-flex;align-items:center;gap:6px;min-height:44px;font-size:14px;font-weight:500;color:var(--accent-text);white-space:nowrap}
.link svg{width:14px;height:14px}
.spotify-load,.sp-play{display:flex;align-items:center;justify-content:center;gap:10px;width:100%;min-height:56px;border:0;border-radius:28px;background:var(--accent-soft);color:var(--accent-text);font-size:16px;font-weight:600}
.spotify-load:hover,.sp-play:hover{background:var(--accent);color:var(--on-accent);text-decoration:none}
.play-icon{display:inline-flex}
.spotify-load svg,.sp-play svg{width:20px;height:20px}
.candidate-slot{display:flex;flex-direction:column;gap:12px}
.candidate-slot:empty{display:none}
.candidate-slot iframe{width:100%;height:152px;border:0;border-radius:12px;color-scheme:normal;background:var(--fill)}
.spotify-hint{margin:0;padding:12px 14px;border-radius:12px;background:var(--warn-soft);color:var(--text);font-size:14px;line-height:20px;border-left:4px solid var(--warn)}
.note{display:flex;gap:8px;align-items:flex-start;margin:0;font-size:14px;line-height:20px;color:var(--text2)}
.note svg{width:18px;height:18px;margin-top:1px;color:var(--accent-text)}
.why{margin:20px auto 0;max-width:68ch;text-align:center;color:var(--text2);overflow-wrap:anywhere}
.why b{color:var(--text);font-weight:600}
.status{display:flex;justify-content:center;margin-top:16px}
.status:empty{display:none}
.status.error{color:var(--err);font-weight:600}
.pill{display:inline-flex;align-items:center;gap:8px;min-height:44px;padding:0 4px 0 14px;border-radius:22px;background:var(--ok-soft);color:var(--ok);font-weight:600}
.pill svg{width:18px;height:18px}
.pill.skip{background:var(--fill);color:var(--text2)}
.pill .sep{font-weight:400}
.pill button{min-height:44px;padding:0 14px;border:0;border-radius:22px;background:transparent;color:var(--accent-text);font-weight:600}
.pill button:hover{background:var(--accent-soft)}
.decide{margin-top:24px;display:flex;align-items:center;justify-content:center;gap:12px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:10px;min-height:52px;padding:0 22px;border:0;border-radius:14px;font-size:17px;font-weight:600;white-space:nowrap}
.btn svg{width:20px;height:20px}
.btn-add{min-width:200px;background:var(--accent);color:var(--on-accent)}
.btn-add kbd{background:var(--kbd-acc);color:inherit;border-color:transparent}
.btn-skip{min-width:150px;background:var(--fill);color:var(--text)}
.btn-ghost{min-width:44px;padding:0 14px;background:transparent;color:var(--accent-text);font-size:15px}
.btn-ghost:hover:not(:disabled),.btn-skip:hover{background:var(--accent-soft)}
.btn[aria-pressed="true"]{box-shadow:0 0 0 3px var(--bg),0 0 0 5px var(--accent)}
.btn-other-m{display:none}
.keys{margin-top:14px;display:flex;justify-content:center;flex-wrap:wrap;gap:8px 20px;font-size:13px;color:var(--text2)}
.keys>span{display:inline-flex;align-items:center;gap:6px}
.paste{margin:16px auto 0;width:100%;max-width:600px}
.paste label{display:block;margin:0 0 6px 2px;font-size:13px;font-weight:600;color:var(--text2)}
.paste .row-in{display:flex;gap:8px}
.paste input{flex:1;min-width:0;min-height:48px;padding:0 14px;border:1px solid var(--text2);border-radius:12px;background:var(--surface)}
.paste input::placeholder{color:var(--text2)}
.paste .btn{min-height:48px;min-width:0;font-size:15px}
.empty-state{margin-top:24px;padding:48px 24px;text-align:center;background:var(--surface);border:1px solid var(--sep);border-radius:18px;color:var(--text2)}
.empty-state svg{width:40px;height:40px;color:var(--accent-text)}
.empty-state p{margin:12px 0 0}
.empty-state .big{font-size:17px;color:var(--text);font-weight:600}
#done-nosong a{display:inline-flex;align-items:center;min-height:44px;padding:0 8px}
.end{margin-top:auto;padding-top:32px;text-align:center;font-size:13px;color:var(--text2)}
.go-add{margin-top:4px}
.back{display:inline-flex;align-items:center;gap:6px;min-height:44px;padding:0 8px;border-radius:10px;font-size:14px;font-weight:600;color:var(--accent-text)}
.back svg{width:16px;height:16px}
.top-row>a.icon-btn{color:var(--text2)}
/* lists */
.list{margin-top:20px;background:var(--surface);border:1px solid var(--sep);border-radius:16px;overflow:hidden}
.row,.nosong article.card{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;min-height:64px;padding:10px 16px}
.row+.row,.nosong article.card+article.card{border-top:1px solid var(--sep)}
.row .cover,.nosong .cover{width:44px;height:44px;border-radius:8px}
.row .cover svg,.nosong .cover svg{width:18px;height:18px}
.rt{flex:1 1 200px;min-width:0}
.rt b,.rt>span{display:block;overflow-wrap:anywhere}
.rt b{font-weight:600}
.rt>span{font-size:13px;color:var(--text2)}
.rt .id{font:13px/1.4 ui-monospace,"Cascadia Mono",Consolas,monospace}
.ra{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin-left:auto}
.tag{display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:600;color:var(--ok);white-space:nowrap}
.tag svg{width:16px;height:16px}
.btn-s{min-height:44px;padding:0 14px;border:0;border-radius:10px;background:var(--fill);font-size:14px;font-weight:600;white-space:nowrap}
.btn-s:hover{background:var(--accent-soft)}
.btn-s[aria-pressed="true"]{box-shadow:0 0 0 2px var(--accent)}
.row.gone .rt{opacity:.6;text-decoration:line-through}
.nosong article.card.skipped .rt{opacity:.6}
.nosong .status,.nosong .more,.nosong .paste,.nosong .candidate-slot{flex-basis:100%;margin:0;padding-left:56px}
.nosong .status{justify-content:flex-start}
.nosong .more .reason{margin:0;font-size:14px;color:var(--text2)}
.nosong .paste{max-width:none}
.nosong .candidate-slot iframe{max-width:600px}
.noaudio{font-size:13px}
details.group{margin-top:20px}
details.group>summary{display:flex;align-items:center;min-height:48px;padding:0 16px;border-radius:12px;background:var(--surface);border:1px solid var(--sep);cursor:pointer;font-weight:600}
/* phone and narrow windows */
@media (max-width:959px){
  .app{grid-template-columns:1fr;background:none}
  .side{display:none}
  body.sheet{overflow:hidden}
  body.sheet .side{display:flex;position:fixed;inset:0;z-index:60;height:auto;border:0;padding:0 16px 24px}
  .sheet-head{display:flex;align-items:center;justify-content:space-between;min-height:56px;position:sticky;top:0;background:var(--side);z-index:1;margin:0 -16px;padding:4px 8px 4px 24px;border-bottom:1px solid var(--sep)}
  .sheet-head b{font-size:17px}
  .top{display:block;position:sticky;top:0;z-index:40;padding:8px 12px 10px;background:var(--glass);-webkit-backdrop-filter:saturate(1.6) blur(18px);backdrop-filter:saturate(1.6) blur(18px);border-bottom:1px solid var(--sep)}
  .top-row{display:flex;align-items:center;gap:4px}
  .picker{flex:1;min-width:0;display:flex;align-items:center;gap:8px;min-height:48px;padding:4px 10px;border:0;border-radius:12px;background:var(--fill);text-align:left}
  .picker .pt{flex:1;min-width:0}
  .picker small,.picker b{display:block;overflow-wrap:anywhere}
  .picker small{font-size:13px;line-height:16px;color:var(--text2)}
  .picker b{font-size:15px;line-height:20px}
  .picker svg{width:18px;height:18px;color:var(--text2)}
  .top .info,.top .icon-btn{background:transparent}
  .top .progress{margin-top:6px;padding-left:4px}
  .top .volume{margin-top:4px;padding:0 4px}
  .main{padding:16px 16px 112px}
  .vhead{display:none}
  .explain{margin:0 0 4px}
  .compare{margin-top:12px;gap:12px}
  .panel{padding:8px 16px 16px;gap:12px;border-radius:16px}
  .cover{width:64px;height:64px;border-radius:10px}
  .cover svg{width:24px;height:24px}
  .mt h3{font-size:17px;line-height:22px}
  .mt p{font-size:14px}
  .play{width:52px;height:52px}
  .why{margin-top:12px;text-align:left;font-size:14px}
  .status{justify-content:flex-start}
  .js .decide{position:fixed;left:0;right:0;bottom:0;z-index:40;margin:0;gap:8px;padding:10px 12px calc(10px + env(safe-area-inset-bottom));background:var(--glass2);-webkit-backdrop-filter:saturate(1.6) blur(18px);backdrop-filter:saturate(1.6) blur(18px);border-top:1px solid var(--sep)}
  .decide .btn{min-height:52px;padding:0 12px}
  .btn-add{flex:1.4;min-width:0}
  .btn-skip{flex:1;min-width:0}
  .btn-undo{width:52px;padding:0!important;background:var(--fill);color:var(--text)}
  .btn-undo .lbl,.decide .btn-other,.decide kbd,.keys{display:none}
  .btn-other-m{display:flex;align-items:center;gap:8px;width:100%;min-height:48px;margin-top:12px;justify-content:center;border:1px solid var(--sep);border-radius:12px;background:var(--surface);color:var(--accent-text);font-weight:600}
  .btn-other-m svg{width:18px;height:18px}
  .paste .row-in{flex-direction:column}
  .nosong .status,.nosong .more,.nosong .paste,.nosong .candidate-slot{padding-left:0}
  .ra{margin-left:0;flex-basis:100%;padding-left:56px}
  .row .ra{flex-basis:auto;padding-left:0;margin-left:auto}
  .nosong .ra{padding-left:0}
  .end{padding-top:24px}
}
@media (hover:none){.play:hover,.spotify-load:hover,.sp-play:hover{background:var(--accent-soft);color:var(--accent-text)}}
"""

# Only one song at a time. TikTok sounds are <audio>; the Spotify players report by postMessage
# (protocol of the Spotify iFrame API: ready -> load_complete_ack, playback_update {isPaused}, command {command:"pause"};
# checked with real embeds in a muted Chrome on 2026-12-06). No third-party script on the page.
PLAYBACK_JS = """
(function(){
  const SPOTIFY='https://open.spotify.com';
  const playing=new Set();
  function frameOf(source){for(const f of document.querySelectorAll('iframe'))if(f.contentWindow===source)return f;return null}
  function stopOthers(except){
    document.querySelectorAll('audio,video').forEach(a=>{if(a!==except&&!a.paused)a.pause()});
    playing.forEach(f=>{if(f!==except){playing.delete(f);if(f.contentWindow)f.contentWindow.postMessage({command:'pause'},SPOTIFY)}});
  }
  window.ttsStopAll=()=>stopOthers(null);  // the page calls this when it shows another sound
  addEventListener('message',e=>{
    if(e.origin!==SPOTIFY||!e.data||typeof e.data!=='object')return;
    const f=frameOf(e.source),d=e.data,p=d.payload||{};
    if(!f)return;
    if(d.type==='ready'){
      e.source.postMessage({command:'load_complete_ack'},SPOTIFY);f.dataset.ready='1';
      if(f.hidden){f.hidden=false;const h=f.parentNode&&f.parentNode.querySelector('.spotify-hint');if(h)h.remove()}
      if(f.dataset.autoplay==='1'){f.dataset.autoplay='';e.source.postMessage({command:'play'},SPOTIFY)}
      return}
    if(d.type==='playback_started'||(d.type==='playback_update'&&p.isPaused===false)){if(!playing.has(f)){stopOthers(f);playing.add(f)}}
    else if(d.type==='playback_update'&&p.isPaused===true)playing.delete(f);
  });
  document.addEventListener('play',e=>{if(e.target instanceof HTMLMediaElement)stopOthers(e.target)},true);
})();
"""

JS = r"""
const SPOTIFY_ID=/^[A-Za-z0-9]{22}$/;
const TOKEN=(document.querySelector('meta[name="tts-token"]')||{}).content||'';  // put in by the server, sent with every POST
const CATALOGS=JSON.parse(document.getElementById('i18n').textContent);
const ICONS=JSON.parse(document.getElementById('icons').textContent);
const LANGS=['en','de'];
let lang='en';
const $=(s,r)=>(r||document).querySelector(s),$$=(s,r)=>Array.from((r||document).querySelectorAll(s));
// ---- texts: every node with data-i18n is re-rendered from the embedded catalogs (textContent only, never innerHTML)
function pick(value,count){
  if(value&&typeof value==='object')return(count===1&&'one' in value)?value.one:(value.other===undefined?'':value.other);
  return value;
}
function tr(key,params){
  params=params||{};
  let v=(CATALOGS[lang]||{})[key];
  if(v===undefined)v=(CATALOGS.en||{})[key];
  if(v===undefined)return key;
  return String(pick(v,params.count)).replace(/\{(\w+)\}/g,(m,n)=>n in params?String(params[n]):m);
}
function setI18n(node,key,params){
  node.dataset.i18n=key;
  if(params&&Object.keys(params).length)node.dataset.i18nParams=JSON.stringify(params);else delete node.dataset.i18nParams;
  node.textContent=tr(key,params);
}
function setI18nAttr(node,attr,key){node.dataset.i18nAttr=attr+':'+key;node.setAttribute(attr,tr(key))}
function applyI18n(root){
  root.querySelectorAll('[data-i18n]').forEach(n=>{
    let p={};try{if(n.dataset.i18nParams)p=JSON.parse(n.dataset.i18nParams)}catch(e){}
    n.textContent=tr(n.dataset.i18n,p);
  });
  root.querySelectorAll('[data-i18n-attr]').forEach(n=>{
    n.dataset.i18nAttr.split(';').forEach(pair=>{const i=pair.indexOf(':');if(i>0)n.setAttribute(pair.slice(0,i).trim(),tr(pair.slice(i+1).trim()))});
  });
}
function chooseLang(){
  try{const s=localStorage.getItem('tts_lang');if(LANGS.includes(s))return s}catch(e){}
  const wanted=navigator.languages&&navigator.languages.length?navigator.languages:[navigator.language];
  for(const l of wanted){const h=String(l||'').toLowerCase().split('-')[0];if(LANGS.includes(h))return h}
  return 'en';
}
function setLang(l,remember){
  lang=l;document.documentElement.lang=l;
  if(remember)try{localStorage.setItem('tts_lang',l)}catch(e){}
  document.querySelectorAll('[data-lang-switch] button[data-lang]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.lang===l)));
  applyI18n(document);
  if(document.getElementById('progress'))progress();
}
function svg(name){
  const s=document.createElementNS('http://www.w3.org/2000/svg','svg');
  s.setAttribute('viewBox','0 0 24 24');s.setAttribute('fill','none');s.setAttribute('stroke','currentColor');
  s.setAttribute('stroke-width','2');s.setAttribute('stroke-linecap','round');s.setAttribute('stroke-linejoin','round');
  s.setAttribute('aria-hidden','true');s.innerHTML=ICONS[name];  // our own constant, never user data
  return s;
}
// ---- the sounds and the views
const QUEUE=$$('.queue article.card');           // "Your call", in group order; one is shown at a time
const GROUP_KEYS=Array.from(new Set(QUEUE.map(c=>c.dataset.group)));
const COUNTED=$$('article.card').filter(c=>c.dataset.group!=='in_playlist');  // what "Decided n of N" counts
const ORIGINAL={};$$('article.card').forEach(c=>{ORIGINAL[c.dataset.id]=c.dataset.candidate||''});
const LISTS=['exact','nosong','unavailable'];      // "done" is not a list: it is only shown when nothing is left
const ADVANCE_MS=450;                            // the pill stays this long before the next sound comes
let routed=null,state={},view='queue',cur=null,explain=false,undoStack=[],advanceTimer=null,sheetOpen=false,loaded=false;
const touched={};                                // decisions made on this page; the first /api/decisions answer never overwrites them
const decided=id=>{const e=state[id];return !!e&&(e.action==='add'||e.action==='skip')};
const inGroup=g=>QUEUE.filter(c=>c.dataset.group===g);
const hashOf=c=>'#'+c.dataset.group+'/'+c.dataset.pos;
function nextOpen(from){  // the next undecided sound after index `from` (wraps around); "already in the playlist" is skipped
  for(let k=1;k<=QUEUE.length;k++){const c=QUEUE[(from+k+QUEUE.length)%QUEUE.length];
    if(c.dataset.group!=='in_playlist'&&!decided(c.dataset.id))return c}
  return null;
}
function route(){
  let h='';try{h=decodeURIComponent(location.hash.slice(1))}catch(e){}  // a broken hash counts as unknown
  const m=h.match(/^([a-z_]+)(?:\/(\d+))?$/),name=m?m[1]:'',pos=m&&m[2]?+m[2]:0;
  let target=null;
  if(LISTS.includes(name)){view=name;cur=null}
  else if(GROUP_KEYS.includes(name)){
    const g=inGroup(name);
    cur=pos?g[Math.min(pos,g.length)-1]:(g.find(c=>!decided(c.dataset.id))||g[0]);view='queue';
    if(hashOf(cur)!==location.hash)target=hashOf(cur);
  }else if(name===''&&!QUEUE.length){  // nothing to decide: the first list with something in it
    view=$('.nosong article.card')?'nosong':$('[data-view=exact] .row')?'exact':'done';cur=null;target='#'+view;
  }else{  // empty, #queue, #done, unknown or stale: the first open sound, "done" only if none is left
    cur=nextOpen(-1);view=cur?'queue':'done';target=cur?hashOf(cur):'#done';
  }
  if(target&&loaded)history.replaceState(null,'',target);  // before the decisions are in, "open" is not known yet
  routed=location.hash;
  show();
}
function settled(){  // after loading: does the address still name what is shown?
  return (view==='queue'&&cur&&hashOf(cur)===location.hash)||(LISTS.includes(view)&&location.hash==='#'+view);
}
let shownView=null;
function show(){
  clearTimeout(advanceTimer);
  if(window.ttsStopAll)window.ttsStopAll();
  document.body.dataset.view=view;
  $$('.view').forEach(v=>v.classList.toggle('on',v.dataset.view===view));
  QUEUE.forEach(c=>c.classList.toggle('current',c===cur));
  if(view==='queue'||view!==shownView)window.scrollTo(0,0);
  shownView=view;
  header();render();
}
function header(){
  const eb=$('#eyebrow'),ti=$('#vtitle'),po=$('#vpos'),ex=$('#explain');
  ex.textContent='';
  const say=key=>{const p=document.createElement('p');setI18n(p,key);ex.appendChild(p)};
  if(view==='queue'){
    const g=cur.dataset.group;
    setI18n(eb,'page.decide_title');setI18n(ti,`page.group_${g}_title`);
    setI18n(po,'page.pos_of',{pos:+cur.dataset.pos,total:inGroup(g).length});
    say(`page.group_${g}_text`);say('page.decide_text');
  }else{
    const v=$('.view[data-view='+view+']');
    setI18n(eb,v.dataset.eyebrow);setI18n(ti,v.dataset.titleKey);
    delete po.dataset.i18n;delete po.dataset.i18nParams;po.textContent=v.dataset.count||'';
    say(v.dataset.textKey);
  }
  po.parentNode.hidden=!po.textContent;
  ex.hidden=!explain;
  $$('[data-info]').forEach(b=>b.setAttribute('aria-expanded',String(explain)));
  // phone: the picker repeats eyebrow, position and title
  ['eyebrow','pos','title'].forEach(n=>{const src=n==='eyebrow'?eb:n==='pos'?po:ti,dst=$('#pk-'+n);
    if(src.dataset.i18n){setI18n(dst,src.dataset.i18n,src.dataset.i18nParams?JSON.parse(src.dataset.i18nParams):null)}
    else{delete dst.dataset.i18n;dst.textContent=src.textContent}});
  const i=QUEUE.indexOf(cur),nav=$('#nav');
  nav.hidden=view!=='queue';
  $('[data-go="-1"]',nav).disabled=i<=0;$('[data-go="1"]',nav).disabled=i<0||i>=QUEUE.length-1;
}
// Moving within the page: a new history entry (Back/Forward work) and the view changes at once.
function nav(h){if(location.hash!==h)history.pushState(null,'',h);route()}
function go(d){const i=QUEUE.indexOf(cur)+d;if(view==='queue'&&i>=0&&i<QUEUE.length)nav(hashOf(QUEUE[i]))}
function advance(){const c=nextOpen(QUEUE.indexOf(cur));nav(c?hashOf(c):'#done')}
// ---- decisions
function spotifyId(text){
  text=(text||'').trim();
  let m=text.match(/open\.spotify\.com\/(?:intl-[a-z-]+\/)?track\/([A-Za-z0-9]{22})/);
  if(m)return m[1];
  m=text.match(/^spotify:track:([A-Za-z0-9]{22})$/);
  if(m)return m[1];
  return SPOTIFY_ID.test(text)?text:null;
}
function banner(on,key){$('#banner').hidden=!on;if(key)setI18n($('#banner-text'),key)}
function setStatus(st,cls,key,params){
  st.className='status'+(cls?' '+cls:'');
  st.textContent='';
  if(key){const s=document.createElement('span');setI18n(s,key,params);st.appendChild(s)}
}
const pastedIn=id=>{const e=state[id];return !!e&&e.action==='add'&&!!e.spotify_id&&e.spotify_id!==ORIGINAL[id]};
function pill(st,card,e){
  st.className='status';st.textContent='';
  const add=e.action==='add',p=document.createElement('span'),s=document.createElement('span'),sep=document.createElement('span'),u=document.createElement('button');
  p.className='pill'+(add?'':' skip');p.appendChild(svg(add?'check':'skip'));
  if(add)setI18n(s,pastedIn(card.dataset.id)?'page.status_will_add_pasted':'page.status_will_add');else setI18n(s,'page.status_skipped');
  p.appendChild(s);
  if(!(QUEUE.includes(card)&&undoStack[undoStack.length-1]===card.dataset.id)){  // the bottom "Undo" already does this
    sep.className='sep';sep.setAttribute('aria-hidden','true');sep.textContent=' · ';
    u.type='button';u.dataset.undo='';setI18n(u,'page.undo');
    p.append(sep,u);
  }
  st.appendChild(p);
}
async function load(){
  try{const r=await fetch('/api/decisions');if(!r.ok)throw new Error(r.status);state=Object.assign(await r.json(),touched);banner(false)}
  catch(e){banner(true,'page.banner_server_down')}
  loaded=true;
}
async function send(id,action,sid){
  const body={music_id:id,action:action};if(sid)body.spotify_id=sid;
  let r;
  try{r=await fetch('/api/decision',{method:'POST',headers:{'Content-Type':'application/json','X-TTS-Token':TOKEN},body:JSON.stringify(body)})}
  catch(e){banner(true,'page.banner_server_down');return fail(id,e)}  // no answer at all: the server is down
  try{
    const j=await r.json();
    if(!r.ok)throw new Error(j.error||r.status);
    state[id]=touched[id]=j.entry;banner(false);render();return true;
  }catch(e){return fail(id,e)}
}
function fail(id,e){
  const k=document.querySelector('[data-id="'+id+'"] .status');
  if(k)setStatus(k,'error','page.status_not_saved',{message:e.message});
  return false;
}
function remember(id){undoStack=undoStack.filter(x=>x!==id);undoStack.push(id)}
async function decide(card,action){
  const id=card.dataset.id;
  if((action==='add'&&!card.dataset.candidate)||card.dataset.group==='in_playlist')return;  // nothing to decide there
  clearTimeout(advanceTimer);
  if(!await send(id,action,action==='add'?card.dataset.candidate:null))return;
  remember(id);render();
  if(view==='queue'&&card===cur)advanceTimer=setTimeout(()=>{if(cur===card)advance()},ADVANCE_MS);
}
async function undoLast(){
  const id=undoStack.pop();if(!id)return;
  if(!await send(id,'reset')){undoStack.push(id);return}
  render();reveal(id);
}
function reveal(id){  // show a sound wherever it lives (Z jumps back to it)
  const el=document.querySelector('[data-id="'+id+'"]');if(!el)return;
  const h=QUEUE.includes(el)?hashOf(el):'#'+el.closest('.view').dataset.view;
  nav(h);  // routes at once, so the row can be scrolled to
  if(!QUEUE.includes(el))el.scrollIntoView({block:'center'});
}
function progress(){  // "{n} of {total} decided" as one sentence; the number stays its own element
  const n=COUNTED.filter(c=>decided(c.dataset.id)).length,total=+$('#progress').dataset.total||0,pr=$('#progress .count');
  const [a,b]=tr('page.progress',{n:'\u0000',total:total}).split('\u0000'),d=document.createElement('b');
  d.id='decided';d.textContent=n;pr.textContent='';pr.append(a,d,b||'');
  $('#bar').style.width=(total?Math.min(100,n/total*100):0).toFixed(2)+'%';
}
function render(){
  $$('article.card').forEach(k=>{
    const id=k.dataset.id,e=state[id],st=$('.status',k),pasted=pastedIn(id),c=pasted?e.spotify_id:ORIGINAL[id];
    if(c)k.dataset.candidate=c;else delete k.dataset.candidate;  // A adds exactly this song: a stored pasted link stays
    syncSlot(k);
    k.classList.remove('adding','skipped');
    $$('button[data-action=add],button[data-action=skip]',k).forEach(b=>b.setAttribute('aria-pressed',String(!!e&&e.action===b.dataset.action&&!pasted)));
    if(e&&e.action==='add'){k.classList.add('adding');pill(st,k,e)}
    else if(e&&e.action==='skip'){k.classList.add('skipped');pill(st,k,e)}
    else setStatus(st,'');
  });
  $$('.row[data-id]').forEach(z=>{
    const e=state[z.dataset.id],gone=e&&e.action==='skip',b=$('button',z);
    if(!b)return;
    z.classList.toggle('gone',!!gone);
    setI18n(b,gone?'page.btn_add_after_all':'page.btn_not_this');
    b.dataset.action=gone?'reset':'skip';
  });
  $$('[data-undo-last]').forEach(b=>{b.disabled=!undoStack.length});
  progress();
  GROUP_KEYS.forEach(g=>{
    const a=$('[data-group-link='+g+']');if(!a)return;
    const items=inGroup(g),d=items.filter(c=>decided(c.dataset.id)).length,finished=g==='in_playlist'||d===items.length;
    $('.ring',a).style.setProperty('--p',String(Math.round(d/items.length*100)));
    $('.ring',a).hidden=finished;$('.tick',a).hidden=!finished;
    a.setAttribute('aria-current',String(view==='queue'&&cur&&cur.dataset.group===g));
  });
  const section=view==='done'?'queue':view;
  $$('[data-tile]').forEach(t=>t.setAttribute('aria-current',String(t.dataset.tile===section)));
  const left=$$('.nosong article.card').filter(c=>!decided(c.dataset.id)).length,dn=$('#done-nosong');
  if(dn){dn.hidden=!left;if(left)setI18n($('a',dn),'page.done_nosong',{count:left})}
}
// ---- TikTok clips: own play button and position slider on a real <audio>
function togglePlay(card){const a=card&&$('audio',card);if(!a)return;if(a.paused){a.volume=volume;a.play().catch(()=>{})}else a.pause()}
function clock(s){s=Math.max(0,Math.floor(s||0));return Math.floor(s/60)+':'+String(s%60).padStart(2,'0')}
function playState(ev){
  const a=ev.target;if(!(a instanceof HTMLAudioElement))return;
  const box=a.closest('[data-id]');if(!box)return;
  const b=$('.tt-play',box),on=!a.paused&&!a.ended;
  if(b){b.classList.toggle('on',on);setI18nAttr(b,'aria-label',on?'page.tt_pause':'page.tt_play')}
}
['play','pause','ended'].forEach(t=>document.addEventListener(t,playState,true));
document.addEventListener('timeupdate',ev=>{
  const a=ev.target;if(!(a instanceof HTMLAudioElement))return;
  const box=a.closest('[data-id]'),s=box&&$('.seek',box),now=box&&$('.now',box);
  if(s&&a.duration)s.value=String(Math.round(a.currentTime/a.duration*1000));
  if(now)now.textContent=clock(a.currentTime);
},true);
document.addEventListener('loadedmetadata',ev=>{const a=ev.target;if(a instanceof HTMLAudioElement&&a._seek!==undefined){a.currentTime=a._seek*a.duration;delete a._seek}},true);
document.addEventListener('input',ev=>{
  const s=ev.target;if(!s.classList||!s.classList.contains('seek'))return;
  const a=$('audio',s.closest('[data-id]')),f=s.value/1000;
  if(a.duration)a.currentTime=f*a.duration;else{a._seek=f;a.preload='metadata';a.load()}
});
// Load Spotify players only on click: ~600 players at once got 429 from Spotify (observed 2026-12-06).
// At most a few stay loaded while you move on; the oldest goes back to its button.
const SPOTIFY_WAIT=10000,MAX_PLAYERS=4;
let players=[];
function loadButton(sid){
  const b=document.createElement('button'),i=document.createElement('span'),l=document.createElement('span');
  b.type='button';b.className='spotify-load';b.dataset.sid=sid;i.className='play-icon';i.appendChild(svg('play'));
  setI18n(l,'page.spotify_play');b.append(i,l);return b;
}
function loadSpotify(slot,sid,autoplay){
  const button=slot.querySelector('.spotify-load');if(button)button.remove();
  const old=slot.querySelector('.spotify-hint');if(old)old.remove();
  let ifr=slot.querySelector('iframe');
  if(!ifr){ifr=document.createElement('iframe');ifr.dataset.i18nAttr='title:page.spotify_frame_title';ifr.title=tr('page.spotify_frame_title');slot.prepend(ifr)}
  ifr.allow='autoplay; encrypted-media';
  ifr.dataset.ready='';ifr.dataset.autoplay=autoplay?'1':'';
  ifr.src='https://open.spotify.com/embed/track/'+sid;
  slot.dataset.sid=sid;
  players=players.filter(s=>s!==slot);players.push(slot);
  while(players.length>MAX_PLAYERS){const s=players[0];unload(s);s.prepend(loadButton(s.dataset.sid))}
  clearTimeout(ifr._watch);
  ifr._watch=setTimeout(()=>{
    if(ifr.dataset.ready||!ifr.isConnected||slot.querySelector('.spotify-hint'))return;
    const p=document.createElement('p');p.className='spotify-hint';p.setAttribute('role','status');setI18n(p,'page.spotify_hint');
    ifr.hidden=true;slot.appendChild(p);
  },SPOTIFY_WAIT);
}
function unload(s){  // back to the button, the player is gone
  const f=s.querySelector('iframe');if(f){clearTimeout(f._watch);f.remove()}
  const h=s.querySelector('.spotify-hint');if(h)h.remove();
  const b=s.querySelector('.spotify-load');if(b)b.remove();
  players=players.filter(x=>x!==s);
}
function syncSlot(k){  // the Spotify player in a card always plays the song A would add
  const s=$('.candidate-slot',k);if(!s)return;
  const want=k.dataset.candidate||'',b=$('.spotify-load',s),have=b?b.dataset.sid:(s.querySelector('iframe')?s.dataset.sid||'':'');
  if(want===have)return;
  unload(s);s.dataset.sid=want;if(want)s.prepend(loadButton(want));
}
function choose(card,sid){loadSpotify(card.querySelector('.candidate-slot'),sid,false)}
function togglePaste(card,open){
  const p=$('.paste',card),more=$('.more',card);
  p.hidden=open===undefined?!p.hidden:!open;if(more)more.hidden=p.hidden;
  $$('[data-other]',card).forEach(b=>b.setAttribute('aria-expanded',String(!p.hidden)));
  if(!p.hidden)$('input',p).focus();
}
function openSheet(on){
  sheetOpen=on;document.body.classList.toggle('sheet',on);
  $('#picker').setAttribute('aria-expanded',String(on));
  const side=$('#side');
  if(on){side.setAttribute('role','dialog');side.setAttribute('aria-modal','true');$('#sheet-done').focus()}
  else{side.removeAttribute('role');side.removeAttribute('aria-modal')}
}
document.addEventListener('click',async ev=>{
  const t=ev.target;
  const lb=t.closest('[data-lang-switch] button[data-lang]');if(lb){setLang(lb.dataset.lang,true);return}
  const s=t.closest('button.spotify-load');if(s){loadSpotify(s.closest('.candidate-slot'),s.dataset.sid,true);return}
  const pl=t.closest('button.tt-play');if(pl){togglePlay(pl.closest('[data-id]'));return}
  if(!loaded&&t.closest('[data-undo],[data-undo-last],button[data-action]'))return;  // saved decisions not known yet
  if(t.closest('[data-undo]')){
    const id=t.closest('[data-id]').dataset.id;clearTimeout(advanceTimer);
    if(await send(id,'reset')){undoStack=undoStack.filter(x=>x!==id);render()}
    return}
  if(t.closest('[data-undo-last]')){undoLast();return}
  const o=t.closest('[data-other]');if(o){togglePaste(o.closest('[data-id]'));return}
  if(t.closest('[data-info]')){explain=!explain;header();return}
  const g=t.closest('[data-go]');if(g){go(+g.dataset.go);return}
  if(t.closest('#picker')){openSheet(true);return}
  if(t.closest('#sheet-done')){openSheet(false);$('#picker').focus();return}
  if(t.closest('#vol-btn')){const p=$('#top-vol');p.hidden=!p.hidden;$('#vol-btn').setAttribute('aria-expanded',String(!p.hidden));return}
  if(sheetOpen&&t.closest('#side a')){openSheet(false);return}
  const b=t.closest('button[data-action]');if(!b)return;
  const card=b.closest('[data-id]'),id=card.dataset.id,action=b.dataset.action;
  if(action==='add'||action==='skip')await decide(card,action);
  else if(action==='paste'){
    const field=$('.paste input',card),sid=spotifyId(field.value),st=$('.status',card);
    if(!sid){setStatus(st,'error','page.status_not_track_link');return}
    card.dataset.candidate=sid;choose(card,sid);
    if(await send(id,'add',sid)){field.value='';remember(id);render()}  // no auto-advance: the pasted song is there to be heard
  }
  else await send(id,action);
});
// ---- keys: A add, S skip, Z undo the last decision, arrows move, Space plays the TikTok clip
document.addEventListener('keydown',ev=>{
  if(ev.metaKey||ev.ctrlKey||ev.altKey)return;
  if(sheetOpen){if(ev.key==='Escape'){openSheet(false);$('#picker').focus()}return}
  const t=ev.target,k=ev.key.length===1?ev.key.toLowerCase():ev.key;
  if(t.closest&&t.closest('input,textarea,select,[contenteditable]')&&!(t.type==='range'&&'asz'.includes(k)&&k.length===1))return;
  if(!loaded&&k.length===1&&'asz'.includes(k)){ev.preventDefault();return}  // until /api/decisions has answered
  if(k==='z'){ev.preventDefault();undoLast();return}
  if(view!=='queue'||!cur)return;
  if(k==='a'){ev.preventDefault();decide(cur,'add')}
  else if(k==='s'){ev.preventDefault();decide(cur,'skip')}
  else if(k==='ArrowRight'){ev.preventDefault();go(1)}
  else if(k==='ArrowLeft'){ev.preventDefault();go(-1)}
  else if(k===' '&&!(t.closest&&t.closest('button,a,summary'))){ev.preventDefault();togglePlay(cur)}
});
// One volume for all TikTok sounds, remembered in the browser. Turning one player turns all of them.
const VOLUME_KEY='tts_volume';
const slider=document.getElementById('volume'),volumeShown=document.getElementById('volume-value');
let volume=1;
try{const v=parseFloat(localStorage.getItem(VOLUME_KEY));if(v>=0&&v<=1)volume=v}catch(e){}
function setVolume(v,remember){
  volume=Math.min(1,Math.max(0,v));
  document.querySelectorAll('audio').forEach(a=>{if(Math.abs(a.volume-volume)>0.001)a.volume=volume});
  slider.value=Math.round(volume*100);volumeShown.textContent=Math.round(volume*100)+' %';
  if(remember)try{localStorage.setItem(VOLUME_KEY,String(volume))}catch(e){}
}
slider.addEventListener('input',()=>setVolume(slider.value/100,true));
document.addEventListener('volumechange',e=>{const a=e.target;if(a instanceof HTMLAudioElement&&Math.abs(a.volume-volume)>0.001)setVolume(a.volume,true)},true);
// Phone: the volume, the progress and previous/next move into the top bar (one element each, so ids stay unique).
const PHONE=matchMedia('(max-width:959px)');
function place(){
  const p=PHONE.matches;
  (p?$('#top-vol'):$('#side-vol')).appendChild($('.volume'));
  (p?$('#top-prog'):$('#main-prog')).appendChild($('#progress'));
  (p?$('#progress'):$('#head-nav')).appendChild($('#nav'));
  if(!p&&sheetOpen)openSheet(false);
}
if(PHONE.addEventListener)PHONE.addEventListener('change',place);else PHONE.addListener(place);
// links (#exact, #same, ...) and Back/Forward; `routed` keeps one change from being handled twice
function outside(){if(sheetOpen)openSheet(false);if(location.hash!==routed)route()}
addEventListener('hashchange',outside);addEventListener('popstate',outside);
setLang(chooseLang(),false);
setVolume(volume,false);
place();
route();
load().then(()=>{if(settled())render();else route()});  // a sound picked before the answer stays picked
"""


def i(key, **params):
    """Attributes that mark a node as catalog text (the client re-renders it in the chosen language)."""
    out = f' data-i18n="{e(key)}"'
    if params:
        out += f' data-i18n-params="{e(json.dumps(params, ensure_ascii=False))}"'
    return out


def x(key, lang="en", **params):
    """The escaped text itself, in the page's server-side language (in the target's wording, see TARGET_TEXTS)."""
    return e(t(_variant.get(key, key), lang=lang, **params))


def ia(lang, **attrs):
    """Translated attributes: ia(lang, **{"aria-label": "page.x"}) -> aria-label="..." data-i18n-attr="aria-label:page.x"."""
    return (" ".join(f'{a}="{x(k, lang)}"' for a, k in attrs.items())
            + f' data-i18n-attr="{";".join(f"{a}:{k}" for a, k in attrs.items())}"')


def duration_text(s):
    return f"{int(s) // 60}:{int(s) % 60:02d}" if isinstance(s, (int, float)) else ""


def https(url):
    return isinstance(url, str) and url.startswith("https://")


def cover(seed, image=None, cls="cover"):
    """A muted gradient (hue from the id) with a note; the TikTok cover on top when there is one."""
    hue = zlib.crc32(str(seed).encode("utf-8")) % 360
    img = (f'<img src="{e(image)}" alt="" loading="lazy" onerror="this.remove()">' if image else "")
    return f'<span class="{cls}" style="--h:{hue}" aria-hidden="true">{icon("note")}{img}</span>'


def tiktok_cover(item, cls="cover"):
    tt = item.get("tiktok") or {}
    return cover(item["music_id"], f'/cover/{item["music_id"]}.jpg' if tt.get("cover_file") else None, cls)


def tiktok_link(item, lang, cls="link"):
    return (f'<a class="{cls}" href="https://www.tiktok.com/music/x-{e(item["music_id"])}" target="_blank" rel="noopener">'
            f'<span{i("page.open_on_tiktok")}>{x("page.open_on_tiktok", lang)}</span>{icon("ext")}</a>')


def play_button(lang, cls="play tt-play"):
    return (f'<button type="button" class="{cls}" {ia(lang, **{"aria-label": "page.tt_play"})}>'
            f'{icon("play", "i-play")}{icon("pause", "i-pause")}</button>')


def tiktok_head(item, lang="en"):
    tt = item.get("tiktok") or {}
    meta = " · ".join(v for v in (tt.get("authorName"), duration_text(tt.get("duration"))) if v)
    if tt.get("title"):
        title = f'<h3>{e(tt["title"])}</h3>'
    else:
        title = f'<h3{i("page.untitled")}>{x("page.untitled", lang)}</h3>'
    return f'<div class="head">{tiktok_cover(item)}<div class="mt">{title}<p>{e(meta)}</p></div></div>'


def audio_player(item, lang="en"):
    tt = item.get("tiktok") or {}
    if tt.get("audio_file"):
        return (f'<div class="player">{play_button(lang)}<div class="track">'
                f'<input type="range" class="seek" min="0" max="1000" step="1" value="0" {ia(lang, **{"aria-label": "page.seek_label"})}>'
                f'<span class="times"><span class="now">0:00</span><span>{e(duration_text(tt.get("duration")))}</span></span></div>'
                f'<audio preload="none" src="/audio/{e(item["music_id"])}.mp3"></audio></div>')
    return f'<p class="muted"{i("page.no_audio")}>{x("page.no_audio", lang)}</p>'


def reason_text(item, lang="en", tag="p"):
    """The reason element: text from the catalog reason.<code>, params carry the user data (inserted as text)."""
    reason = item.get("reason") or {}
    code = reason.get("code")
    if not code:
        return ""
    params = reason.get("params") or {}
    key = "reason." + code
    return f'<{tag} class="reason"{i(key, **params)}>{x(key, lang, **params)}</{tag}>'


def search_link(item, lang, cls="sp-play"):
    if not https(item.get("search_url")):
        return ""
    return (f'<a class="{cls}" href="{e(item["search_url"])}" target="_blank" rel="noopener">{icon("search")}'
            f'<span{i("page.spotify_search")}>{x("page.spotify_search", lang)}</span></a>')


def load_button(sid, lang):
    return (f'<button type="button" class="spotify-load" data-sid="{sid}"><span class="play-icon">{icon("play")}</span>'
            f'<span{i("page.spotify_play")}>{x("page.spotify_play", lang)}</span></button>')


def candidate_block(item, lang="en", siblings=1, in_playlist=False):
    """The Spotify panel: the suggestion with "Play Spotify preview" (the player loads only on click), or none."""
    k = item.get("candidate")
    label = f'<span{i("page.panel_spotify")}>{x("page.panel_spotify", lang)}</span>'
    if k:
        sid = e(k["spotify_id"])
        if k.get("title"):
            title = f'<h3>{e(k["title"])}</h3>'
        else:
            title = f'<h3{i("page.title_not_loaded")}>{x("page.title_not_loaded", lang)}</h3>'
        rest = " · ".join(v for v in (", ".join(k.get("artists") or []), k.get("album"),
                                      str(k["year"]) if k.get("year") else None) if v)
        tag = (f'<span class="tag">{icon("check")}<span{i("page.exact_in_playlist")}>{x("page.exact_in_playlist", lang)}</span></span>'
               if in_playlist else "")
        note = (f'<p class="note">{icon("two")}<span class="siblings"{i("page.siblings", count=siblings)}>'
                f'{x("page.siblings", lang, count=siblings)}</span></p>' if siblings > 1 else "")
        return (f'<section class="panel sp"><div class="plabel">{label}{tag}'
                f'<a class="link" href="https://open.spotify.com/track/{sid}" target="_blank" rel="noopener">'
                f'<span{i("page.spotify_open")}>{x("page.spotify_open", lang)}</span>{icon("ext")}</a></div>'
                f'<div class="head">{cover(k["spotify_id"])}<div class="mt">{title}<p>{e(rest)}</p></div></div>'
                f'<div class="candidate candidate-slot">{load_button(sid, lang)}</div>{note}</section>')
    return (f'<section class="panel sp"><div class="plabel">{label}</div>'
            f'<div class="head"><span class="cover empty" aria-hidden="true">{icon("note")}</span><div class="mt">'
            f'<h3{i("page.group_no_suggestion_title")}>{x("page.group_no_suggestion_title", lang)}</h3></div></div>'
            f'<div class="candidate-slot"></div>{search_link(item, lang)}</section>')


def paste_field(item, lang, open_=False):
    pid = f'paste-{e(item["music_id"])}'
    return (f'<div class="paste"{"" if open_ else " hidden"}><label for="{pid}"{i("page.paste_label")}>{x("page.paste_label", lang)}</label>'
            f'<div class="row-in"><input id="{pid}" type="text" placeholder="{x("page.paste_placeholder", lang)}" '
            f'data-i18n-attr="placeholder:page.paste_placeholder" inputmode="url" autocomplete="off">'
            f'<button type="button" class="btn btn-skip" data-action="paste"><span{i("page.btn_paste")}>{x("page.btn_paste", lang)}</span></button>'
            f'</div></div>')


def decide_buttons(k, lang):
    return (f'<button type="button" class="btn btn-skip" data-action="skip" aria-pressed="false">'
            f'<span{i("page.btn_skip")}>{x("page.btn_skip", lang)}</span><kbd>S</kbd></button>'
            f'<button type="button" class="btn btn-add" data-action="add" aria-pressed="false"{"" if k else " hidden"}>{icon("plus")}'
            f'<span{i("page.btn_add")}>{x("page.btn_add", lang)}</span><kbd>A</kbd></button>')


def card(item, siblings=1, lang="en", group="", pos=0):
    """One sound to decide: TikTok clip and Spotify suggestion side by side, the reason, the decision buttons."""
    k = item.get("candidate")
    sid = e(k["spotify_id"]) if k else ""
    tt = item.get("tiktok") or {}
    badge = (f'<span class="badge"{i("page.official_badge")}>{x("page.official_badge", lang)}</span>'
             if tt.get("original") is False else "")
    tt_panel = (f'<section class="panel tt"><div class="plabel"><span{i("page.panel_tiktok")}>{x("page.panel_tiktok", lang)}</span>'
                f'{badge}{tiktok_link(item, lang)}</div>{tiktok_head(item, lang)}{audio_player(item, lang)}</section>')
    other = f'<span{i("page.btn_other")}>{x("page.btn_other", lang)}</span>'
    expanded = "false" if k else "true"
    return (
        f'<article class="card" data-id="{e(item["music_id"])}" data-candidate="{sid}" data-group="{e(group)}" data-pos="{pos}">'
        f'<div class="compare">{tt_panel}{candidate_block(item, lang, siblings, group == "in_playlist")}</div>'
        f'<p class="why"><b{i("page.why")}>{x("page.why", lang)}</b> {reason_text(item, lang, "span")}</p>'
        f'<div class="status" role="status"></div>'
        f'<button type="button" class="btn-other-m" data-other aria-expanded="{expanded}">{icon("plus")}{other}</button>'
        f'<div class="actions decide">'
        f'<button type="button" class="btn btn-ghost btn-undo" data-undo-last disabled '
        f'{ia(lang, **{"aria-label": "page.btn_undo_last", "title": "page.btn_undo_last"})}>{icon("undo")}'
        f'<span class="lbl"{i("page.undo")}>{x("page.undo", lang)}</span><kbd>Z</kbd></button>'
        f'{"" if group == "in_playlist" else decide_buttons(k, lang)}'
        f'<button type="button" class="btn btn-ghost btn-other" data-other aria-expanded="{expanded}">{other}</button></div>'
        f'{paste_field(item, lang, open_=not k)}'
        f'<div class="keys" aria-hidden="true"><span><kbd>←</kbd><kbd>→</kbd> <span{i("page.keys_nav")}>{x("page.keys_nav", lang)}</span></span>'
        f'<span><kbd{i("page.key_space")}>{x("page.key_space", lang)}</kbd> <span{i("page.keys_play")}>{x("page.keys_play", lang)}</span></span></div>'
        f'</article>'
    )


def nosong_row(item, lang="en"):
    """A sound without song info: one list row (listen, open on TikTok, paste a link, skip)."""
    tt = item.get("tiktok") or {}
    meta = " · ".join(v for v in (tt.get("authorName"), duration_text(tt.get("duration"))) if v)
    title = (f'<b>{e(tt["title"])}</b>' if tt.get("title") else f'<b{i("page.untitled")}>{x("page.untitled", lang)}</b>')
    if tt.get("audio_file"):
        listen = play_button(lang, "play small tt-play") + f'<audio preload="none" src="/audio/{e(item["music_id"])}.mp3"></audio>'
    else:
        listen = f'<span class="muted noaudio"{i("page.no_audio")}>{x("page.no_audio", lang)}</span>'
    return (f'<article class="card" data-id="{e(item["music_id"])}" data-candidate="">{tiktok_cover(item)}'
            f'<div class="rt">{title}<span>{e(meta)}</span></div>'
            f'<div class="ra">{listen}'
            f'<button type="button" class="btn-s" data-other aria-expanded="false"><span{i("page.paste_link")}>{x("page.paste_link", lang)}</span></button>'
            f'<button type="button" class="btn-s" data-action="skip" aria-pressed="false"><span{i("page.btn_skip")}>{x("page.btn_skip", lang)}</span></button>{tiktok_link(item, lang)}</div>'
            f'<div class="status" role="status"></div>'
            f'<div class="more" hidden>{reason_text(item, lang)}{search_link(item, lang, "link")}</div>'
            f'{paste_field(item, lang)}<div class="candidate-slot"></div></article>')


def exact_row(item, already_in=False, lang="en"):
    tt, k = item.get("tiktok") or {}, item["candidate"]
    if already_in:
        end = f'<span class="tag">{icon("check")}<span{i("page.exact_in_playlist")}>{x("page.exact_in_playlist", lang)}</span></span>'
    else:
        end = f'<button type="button" class="btn-s" data-action="skip" data-i18n="page.btn_not_this">{x("page.btn_not_this", lang)}</button>'
    return (f'<div class="row" data-id="{e(item["music_id"])}">{tiktok_cover(item)}'
            f'<div class="rt"><b>{e(tt.get("title") or "")} · {e(tt.get("authorName") or "")}</b>'
            f'<span>Spotify: {e(k.get("title") or "")} · {e(", ".join(k.get("artists") or []))}</span></div>'
            f'<div class="ra">{end}</div></div>')


def back_link(lang):
    """The way back to the start page (where songs go, the export, adding)."""
    return f'<a class="back" href="/">{icon("chevL")}<span{i("web.review_back")}>{x("web.review_back", lang)}</span></a>'


def p_muted(key, lang, **params):
    return f'<p class="muted"{i(key, **params)}>{x(key, lang, **params)}</p>'


def view_title(key, lang, tag="h2", eyebrow=None):
    """A section heading that is only shown without JavaScript (with it, the header above names the view)."""
    small = f'<small{i(eyebrow)}>{x(eyebrow, lang)}</small>' if eyebrow else ""
    return f'<{tag} class="view-title">{small}<span{i(key)}>{x(key, lang)}</span></{tag}>'


def build_page(classification, added=None, lang="en", target="playlist"):
    """added: Spotify ids the tool has already written to the target (<data>/added.json, see main()).
    lang: language of the server-side text (the client switches it by itself).
    target: liked, playlist or show (SAVE_TO); decides the texts that name where the songs go. The default is the
    wording from before the setting existed; main() passes the setting."""
    global _variant
    _variant = {key: f"{key}_{target}" for key in TARGET_TEXTS.get(target, ())}
    try:
        return _build_page(classification, added, lang)
    finally:
        _variant = {}


def _build_page(classification, added, lang):
    added = set(added or ())
    by = {c: [item for item in classification if item["category"] == c] for c in CATEGORIES}
    counts = {c: len(v) for c, v in by.items()}
    groups = {g: [] for g in GROUPS}
    for item in by["check"]:
        groups[group_of(item, added)].append(item)
    suggestions = Counter((item.get("candidate") or {}).get("spotify_id") for item in by["check"])
    to_decide = counts["check"] - len(groups["in_playlist"])  # "already in the playlist" needs no decision
    open_count = to_decide + counts["unknown"]
    exact_in = bool(by["exact"]) and all((item.get("candidate") or {}).get("spotify_id") in added for item in by["exact"])
    exact_key = "page.exact_added_" if exact_in else "page.exact_auto_"
    offered = [(key, keep_same_together(groups[key])) for key in GROUPS if groups[key]]  # a group with 0 items is not offered

    # ---- sidebar: title, the four counts (also the section links), the groups, volume and language
    def tile(view, count, key):
        return (f'<a class="tile" href="#{view}" data-tile="{view}" aria-current="false"><b>{count}</b>'
                f'<span{i(key)}>{x(key, lang)}</span></a>')

    tiles = (tile("exact", counts["exact"], "page.exact_title")
             + tile("queue", to_decide, "page.chip_to_decide") + tile("nosong", counts["unknown"], "page.chip_no_song")
             + tile("unavailable", counts["unavailable"], "page.chip_unavailable"))
    group_links = "".join(
        f'<li><a class="grp" href="#{key}" data-group-link="{key}" aria-current="false">'
        f'<span class="ring" style="--p:0" aria-hidden="true"{" hidden" if key == "in_playlist" else ""}></span>'
        f'<span class="tick"{"" if key == "in_playlist" else " hidden"}>{icon("checkC")}<span class="vh"{i("page.group_done")}>'
        f'{x("page.group_done", lang)}</span></span>'
        f'<span class="gname"{i(f"page.group_{key}_title")}>{x(f"page.group_{key}_title", lang)}</span>'
        f'<span class="n">{len(items)}</span></a></li>' for key, items in offered)
    your_call = (f'<div class="your-call"><div class="navh"><span{i("page.decide_title")}>{x("page.decide_title", lang)}</span>'
                 f'<span>{to_decide}</span></div><ul class="groups">{group_links}</ul></div>' if offered else "")
    switch = "".join(f'<button type="button" data-lang="{code}" aria-pressed="{"true" if code == lang else "false"}">{code.upper()}</button>'
                     for code in LANGUAGES)
    volume = (f'<div class="volume" role="group" aria-label="{x("page.volume_group", lang)}" data-i18n-attr="aria-label:page.volume_group">'
              f'<label for="volume"{i("page.volume_label")}>{x("page.volume_label", lang)}</label>'
              '<input id="volume" type="range" min="0" max="100" step="1" value="100">'
              '<output id="volume-value" for="volume">100 %</output></div>')
    side = (f'<aside class="side" id="side" {ia(lang, **{"aria-label": "page.sections"})}>'
            f'<div class="sheet-head"><b{i("page.sections")}>{x("page.sections", lang)}</b>'
            f'<button type="button" class="btn btn-ghost" id="sheet-done"{i("page.sheet_done")}>{x("page.sheet_done", lang)}</button></div>'
            f'<div class="brand"><h1{i("page.title")}>{x("page.title", lang)}</h1>{p_muted("page.intro", lang, count=len(classification))}</div>'
            f'<nav class="tiles" {ia(lang, **{"aria-label": "page.sections"})}>{tiles}</nav>{your_call}'
            f'<div class="side-foot">{back_link(lang)}<div id="side-vol">{volume}</div>'
            f'<div class="foot-row"><span{i("page.lang_label")}>{x("page.lang_label", lang)}</span>'
            f'<div class="lang-switch" data-lang-switch role="group" aria-label="{x("page.lang_label", lang)}" '
            f'data-i18n-attr="aria-label:page.lang_label">{switch}</div></div></div></aside>')

    # ---- header of the main area (the client fills it for the current view; this is the first view)
    info = f'<button type="button" class="info" data-info aria-expanded="false" {ia(lang, **{"aria-label": "page.info_label"})}>{icon("info")}</button>'
    if offered:
        first_key, first_items = offered[0]
        head_eyebrow, head_title = "page.decide_title", f"page.group_{first_key}_title"
        head_pos = f'<span id="vpos"{i("page.pos_of", pos=1, total=len(first_items))}>{x("page.pos_of", lang, pos=1, total=len(first_items))}</span>'
    else:
        head_eyebrow, head_title, head_pos = "page.decide_title", "page.decide_title", '<span id="vpos"></span>'
    nav = (f'<div class="nav" id="nav"><button type="button" class="icon-btn" data-go="-1" {ia(lang, **{"aria-label": "page.prev"})}>{icon("chevL")}</button>'
           f'<button type="button" class="icon-btn" data-go="1" {ia(lang, **{"aria-label": "page.next"})}>{icon("chevR")}</button></div>')
    before, after = x("page.progress", lang, n="\0", total=open_count).split("\0")  # one sentence, the client re-renders it
    progress = (f'<div class="progress" id="progress" data-total="{open_count}"><span class="count">{before}<b id="decided">0</b>{after}</span>'
                f'<span class="bar"><i id="bar"></i></span>{nav}</div>')
    top = (f'<header class="top" id="top"><div class="top-row">'
           f'<a class="icon-btn" href="/" {ia(lang, **{"aria-label": "web.review_back"})}>{icon("home")}</a>'
           f'<button type="button" class="picker" id="picker" aria-haspopup="dialog" aria-expanded="false" aria-controls="side">'
           f'<span class="pt"><small><span id="pk-eyebrow"></span> · <span id="pk-pos"></span></small><b id="pk-title"></b></span>{icon("chevD")}</button>'
           f'{info}<button type="button" class="icon-btn" id="vol-btn" aria-expanded="false" aria-controls="top-vol" '
           f'{ia(lang, **{"aria-label": "page.volume_label"})}>{icon("speaker")}</button></div>'
           f'<div id="top-vol" hidden></div><div id="top-prog"></div></header>')
    head = (f'<div id="banner" class="banner" role="alert" hidden>{icon("alert")}<span id="banner-text"></span></div>'
            f'<div class="vhead"><div class="vtext"><div class="eyebrow" id="eyebrow"{i(head_eyebrow)}>{x(head_eyebrow, lang)}</div>'
            f'<h2 class="title"><span><span id="vtitle"{i(head_title)}>{x(head_title, lang)}</span>'
            f'<span class="pos">&nbsp;· {head_pos}</span></span>{info}</h2></div><div id="head-nav"></div></div>'
            f'<div class="explain" id="explain" hidden></div><div id="main-prog">{progress}</div>')

    # ---- the views: exact list, the sounds to decide (one at a time), done, no song info, unavailable
    views = []
    rows = "".join(exact_row(item, (item.get("candidate") or {}).get("spotify_id") in added, lang) for item in by["exact"])
    if not by["exact"]:
        exact_body = p_muted("page.none", lang)
    elif exact_in:  # already done: collapsed
        exact_body = (f'<details class="group"><summary{i("page.show_all", count=counts["exact"])}>'
                      f'{x("page.show_all", lang, count=counts["exact"])}</summary><div class="list">{rows}</div></details>')
    else:
        exact_body = f'<div class="list">{rows}</div>'
    views.append(f'<section class="view" data-view="exact" data-eyebrow="{exact_key}title" data-title-key="page.exact_title" '
                 f'data-text-key="{exact_key}text" data-count="{counts["exact"]}">'
                 f'{view_title("page.exact_title", lang, eyebrow=exact_key + "title")}{exact_body}</section>')

    cards = []
    for key, items in offered:
        cards.append(view_title(f"page.group_{key}_title", lang, "h3"))
        cards += [card(item, suggestions[(item.get("candidate") or {}).get("spotify_id")] if item.get("candidate") else 1,
                       lang, key, pos) for pos, item in enumerate(items, 1)]
    views.append(f'<section class="view queue" data-view="queue">{view_title("page.decide_title", lang)}'
                 f'{"".join(cards) if cards else p_muted("page.none", lang)}</section>')

    # the page is only ever served by review_server, so the next step is the start page's add screen; the terminal
    # command stays as the other way
    after = f'<span{i("page.footer_after")}>{x("page.footer_after", lang)}</span>'
    def go_on(cls):  # grey under the cards (blue there is the card's own Add), blue once everything is decided
        return (f'<p><a class="btn {cls} go-add" href="/#add"><span{i("web.review_add")}>{x("web.review_add", lang)}</span></a></p>'
                f'<p><span{i("page.footer_terminal")}>{x("page.footer_terminal", lang)}</span> <code>{e(COMMAND)} add</code></p>')

    next_step = f'<p><span{i("page.footer_intro")}>{x("page.footer_intro", lang)}</span> {after}</p>{go_on("btn-skip")}'
    now_step = f'<p><span{i("page.done_intro")}>{x("page.done_intro", lang)}</span> {after}</p>{go_on("btn-add")}'
    done_body = (f'<div class="empty-state">{icon("checkC")}<p class="big"{i("page.done_title")}>{x("page.done_title", lang)}</p>'
                 f'{now_step}<p id="done-nosong" hidden><a href="#nosong"></a></p></div>'
                 if by["check"] else p_muted("page.none", lang))
    views.append(f'<section class="view" data-view="done" data-eyebrow="page.decide_title" '
                 f'data-title-key="{"page.done_heading" if by["check"] else "page.decide_title"}" '
                 f'data-text-key="page.decide_text">{done_body}</section>')

    unknown = sorted(by["unknown"], key=is_generic)  # stable: own title first, then just "original sound"
    views.append(f'<section class="view" data-view="nosong" data-eyebrow="page.eyebrow_nosong" data-title-key="page.no_song_title" '
                 f'data-text-key="page.no_song_text" data-count="{counts["unknown"]}">{view_title("page.no_song_title", lang)}'
                 + (f'<div class="list nosong">{"".join(nosong_row(item, lang) for item in unknown)}</div>'
                    if unknown else p_muted("page.none", lang)) + '</section>')

    gone = "".join(
        f'<div class="row"><div class="rt"><b class="id">{e(item["music_id"])}</b>{reason_text(item, lang, "span")}</div>'
        f'<div class="ra">{tiktok_link(item, lang)}</div></div>' for item in by["unavailable"])
    views.append(f'<section class="view" data-view="unavailable" data-eyebrow="page.eyebrow_unavailable" '
                 f'data-title-key="page.unavailable_title" data-text-key="page.unavailable_text" data-count="{counts["unavailable"]}">'
                 f'{view_title("page.unavailable_title", lang)}'
                 + (f'<div class="list">{gone}</div>' if gone else p_muted("page.none", lang)) + '</section>')

    footer = f'<footer class="end">{next_step}<p>{back_link(lang)}</p></footer>'

    def fill(value):
        # the browser does not know the platform, so {command} is filled in here
        if isinstance(value, dict):
            return {form: text.replace("{command}", COMMAND) for form, text in value.items()}
        return value.replace("{command}", COMMAND)

    # both catalogs, only what the page needs; "<" is escaped so a text can never end the script element
    texts = {code: {k: fill(v) for k, v in subset(code, ("page.", "reason.", "web.review_")).items()
                    if not k.startswith("page.cli_")} for code in LANGUAGES}
    for code in LANGUAGES:  # the client renders the base keys: give them the target's wording
        texts[code].update({base: texts[code][variant] for base, variant in _variant.items()})
    catalogs = json.dumps(texts, ensure_ascii=False).replace("<", "\\u003c")
    icons = json.dumps({n: ICONS[n] for n in ("check", "skip", "play")}).replace("<", "\\u003c")
    return ('<!doctype html>'
            f'<html lang="{e(lang)}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<meta name="tts-token" content="{TOKEN_PLACEHOLDER}">'
            f'<meta name="color-scheme" content="light dark"><title{i("page.title")}>{x("page.title", lang)}</title>'
            "<script>document.documentElement.classList.add('js')</script>"
            f'<style>{CSS}</style><script>{PLAYBACK_JS}</script></head><body>'
            f'<div class="app">{side}<div class="col">{top}<main class="main"><div class="wrap">{head}'
            f'<div class="views">{"".join(views)}</div>{footer}</div></main></div></div>'
            f'<script type="application/json" id="i18n">{catalogs}</script>'
            f'<script type="application/json" id="icons">{icons}</script><script>{JS}</script></body></html>')


# ---------------------------------------------------------------- the start page (served by review_server at /)

# Same tokens and system fonts as the review page (CSS above); these rules add the steps, the cards and the forms.
START_CSS = """
body.start .main{padding-bottom:40px}
.brand a{display:inline-flex;align-items:center;min-height:44px;color:inherit}
.brand a:hover{text-decoration:none}
.steps{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:4px}
.stp{display:flex;align-items:flex-start;gap:12px;min-height:56px;padding:10px;border-radius:10px;color:var(--text)}
.stp:hover{background:var(--fill);text-decoration:none}
.stp[aria-current="true"]{background:var(--accent-soft)}
.num{flex:none;display:grid;place-items:center;width:28px;height:28px;border-radius:50%;background:var(--fill);font-size:13px;font-weight:700;color:var(--text2)}
.num svg{width:16px;height:16px}
.done .num{background:var(--ok-soft);color:var(--ok)}
.stp b,.stp small{display:block}
.stp b{font-size:14px;line-height:20px;font-weight:600}
.stp small{font-size:13px;line-height:18px;color:var(--text2);overflow-wrap:anywhere}
.screen{width:100%;max-width:760px;margin:0 auto}
.screen h2{margin:0 0 8px;font-size:26px;line-height:32px;font-weight:700;letter-spacing:-.015em}
.screen h3{margin:0;font-size:17px;line-height:22px;font-weight:650}
.lead{margin:0 0 20px;color:var(--text2);max-width:68ch}
.scards,.choices,.howto{list-style:none;margin:0 0 20px;padding:0;display:flex;flex-direction:column;gap:12px}
.scard,.choice,.howto>li,.panel2{background:var(--surface);border:1px solid var(--sep);border-radius:18px;box-shadow:var(--shadow)}
.scard{display:flex;flex-wrap:wrap;align-items:center;gap:12px 16px;padding:16px 20px}
.scard .num{width:36px;height:36px;font-size:15px}
.stt{flex:1 1 140px;min-width:0}
.stt b{display:block;font-size:17px;line-height:22px}
.stt span{display:block;font-size:14px;line-height:20px;color:var(--text2);overflow-wrap:anywhere}
.acts{display:flex;flex-wrap:wrap;gap:8px}
a.btn-s{display:inline-flex;align-items:center;gap:8px;color:var(--text)}
.btn-s svg{width:16px;height:16px}
a.btn-s:hover{text-decoration:none}
a.btn{text-decoration:none}
.go{display:flex;flex-wrap:wrap;gap:12px;margin:8px 0 0}
.go .btn-add{min-width:0}
.safe{margin-top:28px;border-top:1px solid var(--sep);padding-top:8px}
.safe summary{display:flex;align-items:center;min-height:48px;font-weight:600;color:var(--accent-text);cursor:pointer}
.safe ul{margin:4px 0 12px;padding-left:20px}
.safe li{margin:0 0 6px}
.safe p{margin:0 0 4px;font-size:13px;color:var(--text2);overflow-wrap:anywhere}
.choice{display:flex;align-items:flex-start;gap:14px;padding:16px 20px;cursor:pointer}
.choice:has(input:checked){border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
.choice input[type=radio]{flex:none;width:22px;height:22px;margin:1px 0 0;accent-color:var(--accent)}
.choice .ct{flex:1;min-width:0}
.choice .ct>b{font-size:17px;line-height:22px}
.choice .ct>span{display:block;margin-top:4px;font-size:14px;line-height:20px;color:var(--text2)}
.choice .ct>span.badge{display:inline-flex;margin:0 0 0 8px;vertical-align:2px}
.field{margin-top:12px}
.field label{display:block;margin:0 0 6px 2px;font-size:13px;font-weight:600;color:var(--text2)}
.field input{width:100%;min-height:48px;padding:0 14px;border:1px solid var(--text2);border-radius:12px;background:var(--surface)}
.howto{counter-reset:how}
.howto>li{padding:16px 20px;counter-increment:how}
.howto>li>h3{display:flex;align-items:center;gap:12px}
.howto>li>h3::before{content:counter(how);flex:none;display:grid;place-items:center;width:28px;height:28px;border-radius:50%;background:var(--fill);font-size:13px;font-weight:700;color:var(--text2)}
.howto p,.howto ul{margin:8px 0 0}
.howto ul{padding-left:20px}
.copyrow{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:6px}
.copyrow code{font-size:14px;padding:8px 10px}
.box{margin:12px 0;padding:12px 16px;border-radius:12px;font-size:14px;line-height:20px;background:var(--fill);overflow-wrap:anywhere;white-space:pre-line}
.box.warn{background:var(--warn-soft);border-left:4px solid var(--warn)}
.box.ok{background:var(--ok-soft);border-left:4px solid var(--ok)}
.box.err{background:var(--err-soft);border-left:4px solid var(--err)}
.box b{display:block;margin-bottom:2px}
.drop{display:flex;flex-direction:column;align-items:center;gap:10px;margin:16px 0;padding:28px 16px;border:2px dashed var(--text2);border-radius:18px;background:var(--surface);text-align:center}
.drop.over{border-color:var(--accent);background:var(--accent-soft)}
.drop>svg{width:32px;height:32px;color:var(--accent-text)}
.drop b{font-size:17px}
.panel2{margin:16px 0;padding:16px 20px}
.prog{list-style:none;margin:8px 0 0;padding:0;display:flex;flex-direction:column;gap:4px}
.prog li{display:flex;align-items:flex-start;gap:12px;min-height:44px;padding:6px 0;color:var(--text2)}
.prog li.now,.prog li.done{color:var(--text)}
.prog li.now b{font-weight:700}
.prog .pt{flex:1;min-width:0}
.prog b{display:block;font-weight:500;font-size:15px;line-height:22px}
.prog small{display:block;font-size:13px;color:var(--text2)}
.prog .bar{display:block;margin-top:6px}
.prog li.stop .num{background:var(--warn-soft);color:var(--warn)}
.prog li.fail .num{background:var(--err-soft);color:var(--err)}
.prog li.now .num{background:var(--accent);color:var(--on-accent)}
.ubar{display:flex;align-items:center;gap:12px;margin:16px 0;font-size:14px}
.songs{list-style:none;margin:12px 0;padding:0;max-height:420px;overflow:auto;background:var(--surface);border:1px solid var(--sep);border-radius:16px}
.songs li{display:flex;flex-wrap:wrap;align-items:center;gap:4px 12px;min-height:56px;padding:8px 16px}
.songs li+li{border-top:1px solid var(--sep)}
.songs .rt b{font-weight:600}
.count-line{margin:4px 0 0;font-size:14px;color:var(--text2)}
@media (max-width:959px){
  .top-row .tb{flex:1;min-width:0;margin:0;font-size:17px;line-height:22px;font-weight:700;padding-left:4px}
  .screen h2{font-size:22px;line-height:28px}
  .scard,.choice,.howto>li,.panel2{padding:14px 16px}
  .go .btn{flex:1 1 100%}
}
@media (hover:none){#drop-title{display:none}}  /* nothing to drag on a phone: the button says it */
"""


def build_start_page(lang="en"):
    """The start page: what the tool does, the three steps with their state, and one screen per step (where songs
    go, the Spotify app, the TikTok export with progress, adding). The client code fills the states from
    /api/state; every text is a catalog key (web.*, plus the CLI's setup and export texts) in both languages."""
    def tx(key, tag="span", cls="", **params):
        c = f' class="{cls}"' if cls else ""
        return f'<{tag}{c}{i(key, **params)}>{x(key, lang, **params)}</{tag}>'

    def btn(key, attrs, cls="btn-s"):
        return f'<button type="button" class="{cls}" {attrs}{i(key)}>{x(key, lang)}</button>'

    switch = "".join(f'<button type="button" data-lang="{code}" aria-pressed="{"true" if code == lang else "false"}">'
                     f'{code.upper()}</button>' for code in LANGUAGES)
    lang_switch = (f'<div class="lang-switch" data-lang-switch role="group" aria-label="{x("page.lang_label", lang)}" '
                   f'data-i18n-attr="aria-label:page.lang_label">{switch}</div>')
    steps = "".join(
        f'<li><a class="stp" href="{href}" data-step="{n}" aria-current="false"><span class="num">{n}</span>'
        f'<span>{tx(f"web.step{n}", "b")}<small class="st-{n}"></small></span></a></li>'
        for n, href in ((1, "#target"), (2, "#export"), (3, "#add")))
    side = (f'<aside class="side" {ia(lang, **{"aria-label": "web.steps_label"})}>'
            f'<div class="brand"><h1><a href="#start"{i("page.title")}>{x("page.title", lang)}</a></h1></div>'
            f'<nav {ia(lang, **{"aria-label": "web.steps_label"})}><ol class="steps">{steps}</ol></nav>'
            f'<div class="side-foot"><div class="foot-row">{tx("page.lang_label")}{lang_switch}</div></div></aside>')
    top = f'<header class="top"><div class="top-row"><h1 class="tb"{i("page.title")}>{x("page.title", lang)}</h1>{lang_switch}</div></header>'
    banner = f'<div id="banner" class="banner" role="alert" hidden>{icon("alert")}<span id="banner-text"></span></div>'

    cards = "".join(
        f'<li class="scard" data-card="{n}"><span class="num">{n}</span><div class="stt">{tx(f"web.step{n}", "b")}'
        f'<span class="st-{n}"></span></div><div class="acts" id="acts-{n}"></div></li>' for n in (1, 2, 3))
    start = (f'<section class="screen" data-screen="start">{tx("web.start_title", "h2")}{tx("web.intro", "p", "lead")}'
             f'<ol class="scards">{cards}</ol><div class="go"><a class="btn btn-add" id="next" href="#target"></a></div>'
             f'<details class="safe"><summary{i("web.safe_title")}>{x("web.safe_title", lang)}</summary><ul>'
             f'{tx("web.safe_local", "li")}{tx("web.safe_password", "li")}{tx("web.safe_open", "li")}</ul>'
             f'<p id="place-settings"></p><p id="place-data"></p></details></section>')

    def choice(value, title, text, extra=""):
        return (f'<div class="choice-wrap"><label class="choice"><input type="radio" name="target" value="{value}">'
                f'<span class="ct">{tx(title, "b")}{extra}{tx(text)}</span></label></div>')
    playlist_field = (f'<div class="field" id="pl-field" hidden><label for="pl-name"{i("web.playlist_label")}>'
                      f'{x("web.playlist_label", lang)}</label><input id="pl-name" type="text" maxlength="100" '
                      f'autocomplete="off"></div>')
    target = (f'<section class="screen" data-screen="target" hidden>{tx("setup.target_title", "h2")}'
              f'<form id="target-form"><div class="choices" role="radiogroup">'
              f'{choice("liked", "web.liked_title", "web.liked_text", tx("web.default_badge", cls="badge"))}'
              f'{choice("playlist", "web.playlist_title", "web.playlist_text")}{playlist_field}'
              f'{choice("show", "web.show_title", "web.show_text")}</div>'
              f'{tx("web.needs_app", "p", "lead")}<div id="target-msg" class="box err" hidden></div>'
              f'<div class="go"><button type="submit" class="btn btn-add"{i("web.save_continue")}>'
              f'{x("web.save_continue", lang)}</button></div></form></section>')

    dashboard = f'<a class="btn-s" id="dashboard" target="_blank" rel="noopener noreferrer" href="{setup_dashboard()}">{icon("ext")} {tx("web.open_dashboard")}</a>'
    spotify = (f'<section class="screen" data-screen="spotify" hidden>{tx("web.spotify_title", "h2")}'
               f'<div id="sp-show" class="box" hidden></div><div id="sp-steps">'
               f'<p class="box warn">{tx("setup.s1_text")} {tx("web.premium_users")}</p>'
               f'<ol class="howto"><li>{tx("setup.s2_name", "h3")}{tx("web.s2_text", "p")}<p>{dashboard}</p></li>'
               f'<li>{tx("setup.s3_name", "h3")}{tx("web.s3_intro", "p")}<ul>{tx("web.s3_name", "li")}{tx("web.s3_desc", "li")}'
               f'<li>{tx("web.s3_redirect")}<div class="copyrow"><code id="redirect"></code>'
               f'{btn("web.copy", "id=copy")}</div></li>{tx("web.s3_apis", "li")}</ul>{tx("web.s3_save", "p")}</li>'
               f'<li>{tx("setup.s4_name", "h3")}{tx("setup.s4_text", "p")}<div class="field">'
               f'<label for="client-id"{i("web.client_id_label")}>{x("web.client_id_label", lang)}</label>'
               f'<input id="client-id" type="text" inputmode="text" autocomplete="off" spellcheck="false" maxlength="64"></div>'
               f'<p class="count-line" id="cid-saved" hidden></p></li>'
               f'<li>{tx("setup.s5_name", "h3")}{tx("web.s5_text", "p")}<div id="sp-msg" class="box" hidden></div>'
               f'<div class="go"><button type="button" class="btn btn-add" id="connect"></button>'
               f'<a class="btn btn-skip" id="sp-continue" href="#export" hidden{i("web.continue")}>{x("web.continue", lang)}</a>'
               f'<a class="btn-s" id="login-link" target="_blank" rel="noopener" hidden{i("web.connect_open")}>'
               f'{x("web.connect_open", lang)}</a></div></li></ol></div></section>')

    mb = UPLOAD_MB
    export = (f'<section class="screen" data-screen="export" hidden>{tx("web.export_title", "h2")}'
              f'<div id="run" class="panel2" hidden>{tx("web.run_title", "h3")}<ol class="prog" id="prog"></ol>'
              f'<div id="run-msg" class="box" hidden></div><div class="go" id="run-acts"></div></div>'
              f'<div id="ubar" class="ubar" hidden><span id="ubar-text"></span><span class="bar"><i id="ubar-fill"></i></span></div>'
              f'<div id="upload">{tx("cli.export_how", "p", "lead")}'
              f'<div class="drop" id="drop">{icon("upload")}<b id="drop-title"{i("web.drop_title")}>{x("web.drop_title", lang)}</b>'
              f'{btn("web.choose_file", "id=pick", "btn btn-skip")}<span class="muted"{i("web.drop_hint", mb=mb)}>'
              f'{x("web.drop_hint", lang, mb=mb)}</span><input type="file" id="file" class="vh" accept=".zip,.json" tabindex="-1"></div>'
              f'<div id="upload-msg" class="box err" role="alert" hidden></div></div></section>')

    add = (f'<section class="screen" data-screen="add" hidden><h2 id="add-title"{i("web.add_title")}>{x("web.add_title", lang)}</h2>'
           f'<p class="lead" id="add-target"></p><div id="add-msg" class="box" hidden></div><div id="add-body"></div>'
           f'<div class="go" id="add-acts"></div></section>')

    def fill(value):
        if isinstance(value, dict):
            return {form: text.replace("{command}", COMMAND) for form, text in value.items()}
        return value.replace("{command}", COMMAND)

    keys = ("web.", "setup.", "page.title", "page.lang_label", "cli.export_how", "cli.step_", "cli.places_",
            "spotify.created_public")
    texts = {code: {k: fill(v) for k, v in subset(code, keys).items()} for code in LANGUAGES}
    catalogs = json.dumps(texts, ensure_ascii=False).replace("<", "\\u003c")
    icons = json.dumps({n: ICONS[n] for n in ("check", "warn", "alert", "ext")}).replace("<", "\\u003c")
    return ('<!doctype html>'
            f'<html lang="{e(lang)}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<meta name="tts-token" content="{TOKEN_PLACEHOLDER}">'
            f'<meta name="color-scheme" content="light dark"><title{i("page.title")}>{x("page.title", lang)}</title>'
            f'<style>{CSS}{START_CSS}</style></head><body class="start">'
            f'<div class="app">{side}<div class="col">{top}<main class="main"><div class="wrap">{banner}'
            f'{start}{target}{spotify}{export}{add}</div></main></div></div>'
            f'<script type="application/json" id="i18n">{catalogs}</script>'
            f'<script type="application/json" id="icons">{icons}</script><script>{START_JS}</script></body></html>')


def setup_dashboard():
    from .setup_wizard import DASHBOARD  # late: setup_wizard pulls in the Spotify client

    return DASHBOARD


UPLOAD_MB = 100  # shown on the start page; review_server.UPLOAD_MAX is the limit it enforces (a test keeps them equal)

# The start page's client code: reads /api/state (every second while something runs), shows one screen per step
# (#start, #target, #spotify, #export, #add) and sends every POST with the token from the <meta> tag. Texts only via
# textContent from the catalogs; user data (titles, paths, names) is never inserted as HTML.
START_JS = r"""
(function(){
const TOKEN=(document.querySelector('meta[name="tts-token"]')||{}).content||'';
const CATALOGS=JSON.parse(document.getElementById('i18n').textContent);
const ICONS=JSON.parse(document.getElementById('icons').textContent);
const LANGS=['en','de'],SCREENS=['start','target','spotify','export','add'],CLIENT_ID=/^[0-9a-fA-F]{32}$/;
let lang='en',S=null,view='start',timer=null,preview=null,addStarted=false,addError=null,runError=null,uploadPct=null,loginUrl=null;
const $=(s,r)=>(r||document).querySelector(s),$$=(s,r)=>Array.from((r||document).querySelectorAll(s));
function pick(v,c){if(v&&typeof v==='object')return(c===1&&'one' in v)?v.one:(v.other===undefined?'':v.other);return v}
function tr(key,p){
  p=p||{};let v=(CATALOGS[lang]||{})[key];if(v===undefined)v=(CATALOGS.en||{})[key];if(v===undefined)return key;
  return String(pick(v,p.count)).replace(/\{(\w+)\}/g,(m,n)=>!(n in p)?m:(p[n]&&typeof p[n]==='object'?tr(p[n].k):String(p[n])));
}
function put(node,key,params){  // catalog text; params {x:{k:key}} are texts too, so a language switch renders all of it again
  if(!node)return node;node.dataset.i18n=key;
  if(params&&Object.keys(params).length)node.dataset.i18nParams=JSON.stringify(params);else delete node.dataset.i18nParams;
  node.textContent=tr(key,params);return node;
}
function el(tag,cls,key,params){const n=document.createElement(tag);if(cls)n.className=cls;if(key)put(n,key,params);return n}
function applyI18n(){
  $$('[data-i18n]').forEach(n=>{let p={};try{if(n.dataset.i18nParams)p=JSON.parse(n.dataset.i18nParams)}catch(e){}n.textContent=tr(n.dataset.i18n,p)});
  $$('[data-i18n-attr]').forEach(n=>n.dataset.i18nAttr.split(';').forEach(pair=>{const i=pair.indexOf(':');if(i>0)n.setAttribute(pair.slice(0,i).trim(),tr(pair.slice(i+1).trim()))}));
}
function chooseLang(){
  try{const s=localStorage.getItem('tts_lang');if(LANGS.includes(s))return s}catch(e){}
  const wanted=navigator.languages&&navigator.languages.length?navigator.languages:[navigator.language];
  for(const l of wanted){const h=String(l||'').toLowerCase().split('-')[0];if(LANGS.includes(h))return h}
  return 'en';
}
function setLang(l,remember){
  lang=l;document.documentElement.lang=l;
  if(remember)try{localStorage.setItem('tts_lang',l)}catch(e){}
  $$('[data-lang-switch] button[data-lang]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.lang===l)));
  applyI18n();
}
function svg(name){
  const s=document.createElementNS('http://www.w3.org/2000/svg','svg');
  for(const [k,v] of [['viewBox','0 0 24 24'],['fill','none'],['stroke','currentColor'],['stroke-width','2'],['stroke-linecap','round'],['stroke-linejoin','round'],['aria-hidden','true']])s.setAttribute(k,v);
  s.innerHTML=ICONS[name];return s;  // our own constant, never user data
}
function box(node,kind,key,params){node.className='box'+(kind?' '+kind:'');node.textContent='';if(key)put(node,key,params);node.hidden=false;return node}
function hide(node){node.hidden=true;node.textContent=''}
function answerText(node,a){  // the server's answer: its key in this page's language, else its text
  const j=a.json||{},mb=Math.round(((S&&S.upload_max)||104857600)/1048576);
  if(j.key&&tr(j.key)!==j.key)put(node,j.key,{how:{k:'cli.export_how'},mb:mb});else{delete node.dataset.i18n;node.textContent=j.error||String(a.status)}
}
async function api(path,body){
  try{
    const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-TTS-Token':TOKEN},body:JSON.stringify(body||{})});
    let j={};try{j=await r.json()}catch(e){}
    return {ok:r.ok,status:r.status,json:j||{}};
  }catch(e){down(true);return {ok:false,status:0,json:{key:'web.server_down'}}}
}
function down(on){const b=$('#banner');if(on)put($('#banner-text'),'web.server_down');b.hidden=!on}
function busy(){return !!S&&(S.run.state==='running'||S.spotify.login==='waiting'||S.add.state==='running'||uploadPct!==null)}
function schedule(){clearTimeout(timer);timer=setTimeout(refresh,busy()?1000:5000)}
async function refresh(){
  try{const r=await fetch('/api/state',{cache:'no-store'});if(!r.ok)throw new Error(r.status);S=await r.json();down(false)}
  catch(e){down(true);schedule();return}
  render();schedule();
}
// ---- what comes next
const connected=()=>S.spotify.connected&&S.spotify.scopes_ok;
function next(){
  if(!S.target)return['#target','web.next_target'];
  if(S.target!=='show'&&!connected())return['#spotify','web.next_spotify'];
  const st=S.run.state;
  if(st==='running')return['#export','web.next_progress'];
  if(!S.review.exists)return['#export',st==='idle'?'web.next_export':'web.next_progress'];
  if(S.review.decided<S.review.to_decide)return['/review.html','web.next_review'];
  return['#add',S.target==='show'?'web.next_show':'web.next_add'];
}
function stepStates(){
  const t=S.target,run=S.run,rv=S.review,keys=run.step_keys||[];
  const one=[[t?'web.st_target_'+t:'web.st_target_none',t==='playlist'?{name:S.playlist}:{}]];
  if(t&&t!=='show')one.push([connected()?'web.st_spotify_on':'web.st_spotify_off',{}]);
  const two={idle:['web.st_export_none',{}],running:['web.st_export_running',{n:(run.step||0)+1,total:keys.length}],
    stopped:['web.st_export_stopped',{}],incomplete:['web.st_export_stopped',{}],failed:['web.st_export_failed',{}],
    done:['web.st_export_done',{count:run.favorites||0}]}[run.state]||['web.st_export_none',{}];
  const three=rv.exists?['web.st_choose_open',{n:rv.decided,total:rv.to_decide}]:['web.st_choose_none',{}];
  return {1:{lines:one,done:!!t&&(t==='show'||connected())},2:{lines:[two],done:run.state==='done'},
          3:{lines:[three],done:S.add.state==='done'}};
}
function renderSteps(){
  const st=stepStates();
  for(const n of [1,2,3]){
    $$('.st-'+n).forEach(node=>{node.textContent='';st[n].lines.forEach(([k,p],i)=>{if(i)node.append(' · ');node.append(el('span','',k,p))})});
    $$('[data-step="'+n+'"],[data-card="'+n+'"]').forEach(c=>{
      c.classList.toggle('done',st[n].done);const num=$('.num',c);num.textContent='';
      if(st[n].done)num.appendChild(svg('check'));else num.textContent=n;
    });
  }
  $('[data-step="3"]').href=S.review.exists?'/review.html':'#export';
  const a1=$('#acts-1'),a2=$('#acts-2'),a3=$('#acts-3');[a1,a2,a3].forEach(a=>a.textContent='');
  const link=(href,key)=>{const a=el('a','btn-s',key);a.href=href;return a};
  a1.append(link('#target',S.target?'web.change':'web.open'));
  if(S.target&&S.target!=='show')a1.append(link('#spotify','web.next_spotify'));
  a2.append(link('#export','web.open'));
  if(S.review.exists){a3.append(link('/review.html','web.open'),link('#add',S.target==='show'?'web.next_show':'web.next_add'))}
  const [href,key]=next(),b=$('#next');b.href=href;put(b,key);
  put($('#place-settings'),'cli.places_settings',{path:S.places.settings});
  put($('#place-data'),'cli.places_data',{path:S.places.data});
}
// ---- where songs go
function initTarget(){
  const t=S.target||'liked';
  $$('input[name=target]').forEach(r=>{r.checked=r.value===t});
  $('#pl-name').value=S.playlist||'';togglePlaylist();
  if(S.target_error){box($('#target-msg'),'err');$('#target-msg').textContent=S.target_error}else hide($('#target-msg'));
}
function togglePlaylist(){const on=($('input[name=target]:checked')||{}).value==='playlist';$('#pl-field').hidden=!on}
async function saveTarget(ev){
  ev.preventDefault();
  const v=($('input[name=target]:checked')||{}).value,body={save_to:v};
  if(v==='playlist')body.playlist_name=$('#pl-name').value;
  const r=await api('/api/target',body);
  if(!r.ok){answerText(box($('#target-msg'),'err'),r);return}
  hide($('#target-msg'));await refresh();go(v==='show'?next()[0]:'#spotify');
}
// ---- the Spotify app
function renderSpotify(){
  const show=S.target==='show',sp=S.spotify,msg=$('#sp-msg');
  $('#sp-steps').hidden=show;
  if(show)box($('#sp-show'),'','web.connect_show');else hide($('#sp-show'));
  $('#redirect').textContent=S.redirect_uri;$('#dashboard').href=S.dashboard;
  const saved=$('#cid-saved');if(sp.client_id){saved.hidden=false;put(saved,'web.client_id_saved',{id:sp.client_id})}else saved.hidden=true;
  put($('#connect'),connected()?'web.connect_again':'web.connect');
  $('#connect').className='btn '+(connected()?'btn-skip':'btn-add');  // once connected, "Continue" is the next step
  $('#sp-continue').className='btn '+(connected()?'btn-add':'btn-skip');
  $('#sp-continue').hidden=!connected();$('#sp-continue').href=next()[0];
  if(connected())$('#sp-continue').after($('#connect'));else $('#connect').after($('#sp-continue'));
  $('#login-link').hidden=!(sp.login==='waiting'&&loginUrl);if(loginUrl)$('#login-link').href=loginUrl;
  if(sp.login==='waiting')box(msg,'','web.connect_waiting');
  else if(sp.login==='failed'){
    box(msg,'err','setup.s5_failed',{message:sp.error||''});
    msg.append('\n',el('span','','web.redirect_hint',{redirect:S.redirect_uri}));
    if(sp.hint_403)msg.append('\n',el('span','','setup.s5_hint_403'));
  }
  else if(connected())box(msg,'ok',S.target==='liked'?'setup.s5_ok_liked':'setup.s5_ok');
  else if(sp.connected&&!sp.scopes_ok)box(msg,'warn','web.scope_other');
  else if(!msg.dataset.keep)hide(msg);
}
async function connect(){
  const msg=$('#sp-msg'),input=$('#client-id'),v=input.value.trim();
  delete msg.dataset.keep;
  if(v&&!CLIENT_ID.test(v)){box(msg,'err','web.client_id_invalid');msg.dataset.keep='1';return}
  if(!v&&!S.spotify.client_id){box(msg,'err','web.client_id_missing');msg.dataset.keep='1';return}
  const w=window.open('about:blank','_blank');  // opened inside the click, so the browser doesn't block it as a pop-up
  if(v){const r=await api('/api/client-id',{client_id:v});if(!r.ok){if(w)w.close();answerText(box(msg,'err'),r);msg.dataset.keep='1';return}input.value=''}
  const r=await api('/api/connect',{});
  if(!r.ok){if(w)w.close();answerText(box(msg,'err'),r);msg.dataset.keep='1';return}
  loginUrl=r.json.url;
  if(w){try{w.opener=null}catch(e){}w.location.href=loginUrl}
  await refresh();
}
async function copyRedirect(){
  const b=$('#copy');
  try{await navigator.clipboard.writeText(S.redirect_uri)}catch(e){const s=getSelection(),g=document.createRange();g.selectNodeContents($('#redirect'));s.removeAllRanges();s.addRange(g);return}
  put(b,'web.copied');setTimeout(()=>put(b,'web.copy'),2000);
}
// ---- the TikTok export
function renderExport(){
  const run=S.run,keys=run.step_keys||[],st=run.state,mb=Math.round(S.upload_max/1048576);
  const ub=$('#ubar');ub.hidden=uploadPct===null;
  if(uploadPct!==null){put($('#ubar-text'),'web.uploading',{percent:uploadPct});$('#ubar-fill').style.width=uploadPct+'%'}
  $('#upload').hidden=st==='running'||uploadPct!==null;
  put($('#drop-title'),st==='idle'?'web.drop_title':'web.upload_again');
  $$('#upload .lead').forEach(p=>p.hidden=st!=='idle'||!!$('#upload-msg').textContent);  // the type error repeats it
  const hint=$('[data-i18n="web.drop_hint"]');if(hint)put(hint,'web.drop_hint',{mb:mb});
  const panel=$('#run');panel.hidden=st==='idle';if(st==='idle')return;
  const list=$('#prog');list.textContent='';
  keys.forEach((k,i)=>{
    const li=el('li'),num=el('span','num'),pt=el('span','pt');
    let cls=st==='done'||(run.step!==null&&i<run.step)?'done':'';
    if(run.step===i&&st==='running')cls='now';
    if(run.step===i&&(st==='stopped'||st==='incomplete'))cls='stop';
    if(run.step===i&&st==='failed')cls='fail';
    li.className=cls;
    if(cls==='done')num.appendChild(svg('check'));else if(cls==='stop')num.appendChild(svg('warn'));else if(cls==='fail')num.appendChild(svg('alert'));else num.textContent=i+1;
    pt.appendChild(el('b','',k));
    const counts=i===1&&run.favorites?[run.tiktok_done,run.favorites,'web.run_tiktok']:i===2&&run.spotify_total?[run.spotify_done,run.spotify_total,'web.run_spotify']:null;
    if(counts&&(cls==='now'||cls==='stop'||cls==='done')){
      pt.appendChild(el('small','',counts[2],{done:counts[0],count:counts[1]}));
      const bar=el('span','bar'),fill=el('i');fill.style.width=Math.min(100,counts[0]/counts[1]*100).toFixed(1)+'%';bar.appendChild(fill);pt.appendChild(bar);
    }
    li.append(num,pt);list.appendChild(li);
  });
  const msg=$('#run-msg'),acts=$('#run-acts');acts.textContent='';
  const action=(key,body,cls)=>{const b=el('button',cls||'btn btn-skip',key);b.type='button';b.onclick=async()=>{runError=null;const r=await api('/api/run',body);if(!r.ok)runError=r;await refresh()};return b};
  if(st==='running')box(msg,'','web.run_note');
  else if(st==='stopped'||st==='incomplete'){
    box(msg,'warn');
    if(run.cut_off)msg.append(el('b','','web.run_cut_title'),el('span','','web.run_cut_text'));
    else msg.append(el('b','','web.run_stopped_title'),el('span','','web.run_stopped_text'),'\n',el('span','','web.run_missing_text'));
    acts.append(action('web.resume',{},'btn btn-add'),action('web.resume_missing',{accept_missing:true}));
  }else if(st==='failed'){
    box(msg,'err');
    if(run.message)msg.append(el('b','','web.prereq_title'),document.createTextNode(run.message));
    else msg.append(el('span','','cli.step_failed',{name:{k:keys[run.step]||''},code:run.code}),'\n',el('span','','web.run_log',{path:run.log}));
    acts.append(action('web.retry',{}));
  }else if(st==='done'){
    box(msg,'ok','web.run_done',{count:run.favorites||0});
    const a=el('a','btn btn-add','web.next_review');a.href='/review.html';acts.append(a);
  }
  // the answer to a refused click stays until the run starts or the user goes elsewhere (this panel is redrawn
  // on every refresh)
  if(st==='running')runError=null;else if(runError)answerText(box(msg,'err'),runError);
}
function upload(file){
  const msg=$('#upload-msg'),mb=Math.round(S.upload_max/1048576);hide(msg);
  const name=file.name||'',ext=name.includes('.')?name.split('.').pop().toLowerCase():'';
  if(!['zip','json'].includes(ext)){put(box(msg,'err'),'web.upload_type',{how:{k:'cli.export_how'}});renderExport();return}
  if(file.size>S.upload_max){box(msg,'err','web.upload_too_large',{mb:mb});return}
  if(!file.size){box(msg,'err','web.upload_empty');return}
  const x=new XMLHttpRequest();
  x.open('POST','/api/upload');x.setRequestHeader('X-TTS-Token',TOKEN);
  x.setRequestHeader('X-TTS-Filename',encodeURIComponent(name));x.setRequestHeader('Content-Type','application/octet-stream');
  x.upload.onprogress=e=>{if(e.lengthComputable){uploadPct=Math.round(e.loaded/e.total*100);renderExport()}};
  x.onload=()=>{uploadPct=null;let j={};try{j=JSON.parse(x.responseText)}catch(e){}if(x.status!==200)answerText(box(msg,'err'),{json:j,status:x.status});refresh()};
  x.onerror=()=>{uploadPct=null;down(true);renderExport()};
  uploadPct=0;renderExport();x.send(file);
}
// ---- adding (or the list for "just show me")
async function loadPreview(){preview=null;renderAdd();preview=await api('/api/add/preview',{});renderAdd()}
function songList(songs,links){
  const ul=el('ul','songs');
  songs.forEach(s=>{
    const li=el('li'),rt=el('div','rt'),b=el('b');b.textContent=s.spotify_title||s.title;rt.appendChild(b);
    if(s.artists){const a=el('span');a.textContent=s.artists;rt.appendChild(a)}
    li.appendChild(rt);
    if(links){const a=el('a','link','web.open_song');a.href=s.url;a.target='_blank';a.rel='noopener noreferrer';a.prepend(svg('ext'));li.appendChild(a)}
    ul.appendChild(li);
  });
  return ul;
}
function renderAdd(){
  const msg=$('#add-msg'),body=$('#add-body'),acts=$('#add-acts'),head=$('#add-target'),ad=S.add;
  body.textContent='';acts.textContent='';hide(msg);head.textContent='';
  put($('#add-title'),S.target==='show'?'web.show_list_title':'web.add_title');
  const back=el('a','btn btn-skip','web.open_review');back.href='/review.html';
  if(addStarted&&ad.state&&ad.state!=='idle'){
    put(head,ad.target==='liked'?'web.add_to_liked':'web.add_to_playlist',{name:ad.playlist||S.playlist});
    if(ad.state==='running'){
      box(msg,'','web.adding',{done:ad.done||0,total:ad.total||0});
      const bar=el('span','bar'),fill=el('i');fill.style.width=(ad.total?Math.min(100,(ad.done||0)/ad.total*100):0).toFixed(1)+'%';bar.appendChild(fill);msg.append('\n',bar);
      return;
    }
    if(ad.state==='failed'){box(msg,'err','web.add_failed',{message:ad.error||''});acts.append(back);return}
    box(msg,'ok','web.add_result',{added:ad.added||0,present:ad.present||0,rejected:ad.rejected||0});
    if(ad.added)msg.append('\n',el('span','',ad.target==='liked'?'web.add_next_liked':'web.add_next_playlist',{name:ad.playlist||''}));
    if(ad.public)msg.append('\n',el('span','','spotify.created_public'));
    body.appendChild(el('p','lead','web.add_later'));acts.append(back);
    return;
  }
  if(!preview)return;
  const p=preview.json||{};
  if(!preview.ok){
    answerText(box(msg,'err'),preview);
    const fix={'web.not_connected':['#spotify','web.next_spotify'],'web.no_classification':['#export','web.next_export']}[p.key];
    if(fix){const a=el('a','btn btn-add',fix[1]);a.href=fix[0];acts.append(a)}
    return;
  }
  const songs=p.songs||[];
  if(p.target==='show'){
    put(head,'web.show_count',{count:songs.length});
    if(songs.length){body.appendChild(songList(songs,true));body.appendChild(el('p','lead','web.show_end'))}
    else box(msg,'','web.show_empty');
    acts.append(back);return;
  }
  put(head,p.target==='liked'?'web.add_to_liked':'web.add_to_playlist',{name:p.playlist||''});
  const line=el('p','count-line');line.append(el('span','','web.add_count',{count:p.count}),' · ',el('span','','web.add_present',{count:p.present||0}));
  body.appendChild(line);
  if(songs.length)body.appendChild(songList(songs,false));else box(msg,'','web.add_nothing');
  if(p.count){
    const b=el('button','btn btn-add','web.add_button',{count:p.count});b.type='button';
    // addError survives the next render (the page redraws this list on every refresh); a changed playlist name
    // loads the list again, so the next yes is for what is shown
    b.onclick=async()=>{b.disabled=true;addStarted=true;addError=null;const r=await api('/api/add',{ids:p.ids,target:p.target,playlist_key:p.playlist_key||null});if(!r.ok){addStarted=false;addError=r;if((r.json||{}).key==='web.list_changed'){await loadPreview();return}renderAdd();return}await refresh()};
    acts.append(b);
  }
  if(addError)answerText(box(msg,'err'),addError);
  acts.append(back);
}
// ---- screens
function render(){
  if(!S)return;
  renderSteps();renderSpotify();renderExport();
  if(view==='add'&&(addStarted||preview))renderAdd();
}
function route(){
  const h=location.hash.slice(1);view=SCREENS.includes(h)?h:'start';
  $$('.screen').forEach(s=>{s.hidden=s.dataset.screen!==view});
  const step={target:'1',spotify:'1',export:'2',add:'3'}[view]||'';
  $$('.stp').forEach(a=>a.setAttribute('aria-current',String(a.dataset.step===step)));
  runError=null;
  if(S&&view==='target')initTarget();
  if(S&&view==='add'){addStarted=addStarted&&S.add.state!=='idle';addError=null;if(!addStarted)loadPreview();else renderAdd()}
  window.scrollTo(0,0);
}
function go(href){if(href.charAt(0)!=='#'){location.href=href;return}if(location.hash===href)route();else location.hash=href}
// ---- wiring
$$('[data-lang-switch] button[data-lang]').forEach(b=>b.addEventListener('click',()=>{setLang(b.dataset.lang,true);render()}));
$('#target-form').addEventListener('submit',saveTarget);
$$('input[name=target]').forEach(r=>r.addEventListener('change',togglePlaylist));
$('#connect').addEventListener('click',connect);
$('#copy').addEventListener('click',copyRedirect);
$('#pick').addEventListener('click',()=>$('#file').click());
$('#file').addEventListener('change',e=>{const f=e.target.files[0];e.target.value='';if(f)upload(f)});
const drop=$('#drop');
['dragenter','dragover'].forEach(t=>drop.addEventListener(t,e=>{e.preventDefault();drop.classList.add('over')}));
['dragleave','drop'].forEach(t=>drop.addEventListener(t,()=>drop.classList.remove('over')));
drop.addEventListener('drop',e=>{e.preventDefault();const f=e.dataTransfer&&e.dataTransfer.files[0];if(f)upload(f)});
addEventListener('hashchange',route);
setLang(chooseLang(),false);
refresh().then(route);
})();
"""


def already_added():
    """(target, ids): where songs go now (SAVE_TO) and the Spotify ids the tool already wrote there: Liked Songs, or
    the stored playlist (playlist.json; entries without a playlist count for it); none for "show"."""
    from . import spotify_add  # late: it pulls in the HTTP client, which the page itself doesn't need

    target = spotify_add.save_to_or_default()
    added = read_json(data_dir() / "added.json") or {}
    record = read_json(data_dir() / "playlist.json") or {}
    if target == spotify_add.SHOW or not isinstance(added, dict):
        return target, set()
    record = record if isinstance(record, dict) else {}
    target_id = spotify_add.LIKED if target == spotify_add.LIKED else record.get("id")
    return target, {sid for sid in added if spotify_add.added_to(added, sid, target_id)}


def write_page():
    """Builds <data>/review.html for the target in use; returns its path, or None without a classification."""
    classification = read_json(data_dir() / "classification.json")
    if classification is None:
        return None
    target = page_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    save_to, added = already_added()
    write_text_atomic(target, build_page(classification, added, target=save_to))
    return target


def main(argv=None):
    target = write_page()
    if target is None:
        print(t("page.cli_missing_classification", path=data_dir() / "classification.json"), file=sys.stderr)
        return 1
    print(t("page.cli_written", path=target))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

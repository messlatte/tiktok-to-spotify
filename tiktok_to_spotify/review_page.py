"""Builds the review page <data>/review.html from <data>/classification.json (one file, no external CSS/JS).

The page shows: counters per category, the exact matches that are added automatically (with "Not this one"), the
cards to check, the sounds without a song and the ones that could not be loaded. Decisions go by fetch to
review_server.py (<data>/decisions.json).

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


CSS = """
:root{--bg:#f4f5f7;--card:#fff;--text:#16181d;--muted:#5c6370;--border:#dde0e6;--accent:#1a7f4b;--accent-text:#fff;
--warn:#a35a00;--warn-bg:#fff4e0;--gray:#e9ebef;--error:#b3261e}
@media (prefers-color-scheme:dark){:root{--bg:#101215;--card:#1b1e24;--text:#eceef2;--muted:#9aa1ad;--border:#2d323b;
--accent:#3ecf80;--accent-text:#08140d;--warn:#ffb454;--warn-bg:#2b2112;--gray:#2a2e36;--error:#ff8a80}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:16px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
.page{max-width:1180px;margin:0 auto;padding:16px 16px 84px}
.volume{position:fixed;right:16px;bottom:16px;z-index:10;display:flex;align-items:center;gap:10px;background:var(--card);color:var(--text);border:1px solid var(--border);border-radius:999px;padding:8px 16px;box-shadow:0 4px 18px rgba(0,0,0,.18);font-size:.9rem}
.volume input{width:150px;accent-color:var(--accent);margin:0}
.volume output{min-width:3.2em;text-align:right;font-variant-numeric:tabular-nums}
@media (max-width:520px){.volume{left:12px;right:12px;bottom:12px;justify-content:space-between}.volume input{flex:1;width:auto}}
.topbar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.lang-switch{display:inline-flex;border:1px solid var(--border);border-radius:10px;overflow:hidden}
.lang-switch button{border:0;border-radius:0;padding:6px 12px;font-size:.9rem}
.lang-switch button[aria-pressed="true"]{background:var(--accent);color:var(--accent-text);font-weight:600}
h1{font-size:1.5rem;margin:8px 0 4px}
h2{font-size:1.2rem;margin:32px 0 6px}
h3.group{font-size:1.05rem;margin:26px 0 4px}h3.group .count{color:var(--muted);font-weight:400}
details.group>summary{cursor:pointer;font-weight:600;font-size:1.05rem;margin:26px 0 8px}
.siblings{margin:0;font-size:.88rem;color:var(--warn)}
.muted{color:var(--muted);font-size:.92rem;margin:0 0 12px}
.counters{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}
.chip{background:var(--card);border:1px solid var(--border);border-radius:999px;padding:6px 14px;font-size:.92rem}
.chip b{font-size:1.05rem}
#banner{display:none;background:var(--warn-bg);color:var(--warn);border:1px solid var(--warn);border-radius:10px;padding:10px 14px;margin:12px 0}
.list{background:var(--card);border:1px solid var(--border);border-radius:12px;overflow:hidden}
.row{display:flex;gap:12px;align-items:center;justify-content:space-between;padding:10px 14px;border-top:1px solid var(--border)}
.row:first-child{border-top:0}
.row .pair{min-width:0}
.row .tt,.row .sp{overflow-wrap:anywhere}
.row .sp{color:var(--muted);font-size:.92rem}
.row.gone .pair{opacity:.5;text-decoration:line-through}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,360px),1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:14px;display:flex;flex-direction:column;gap:10px;min-width:0}
.card.adding{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
.card.skipped{opacity:.6}
.head{display:flex;gap:12px;align-items:flex-start}
.head img,.head .placeholder{width:72px;height:72px;border-radius:10px;object-fit:cover;flex:none;background:var(--gray)}
.head h3{margin:0;font-size:1.02rem;overflow-wrap:anywhere}
.head p{margin:2px 0 0;color:var(--muted);font-size:.9rem;overflow-wrap:anywhere}
audio{width:100%;height:40px}
.reason{margin:0;font-size:.92rem;background:var(--gray);border-radius:10px;padding:8px 10px}
.candidate-slot iframe{width:100%;height:152px;border:0;border-radius:12px;color-scheme:normal}
.spotify-load{display:flex;align-items:center;gap:12px;width:100%;padding:10px 14px;border-radius:12px;background:var(--gray);border:1px solid var(--border);color:var(--text);font-weight:600;text-align:left}
.spotify-load:hover,.spotify-load:focus-visible{border-color:var(--accent)}
.play-icon{display:inline-flex;align-items:center;justify-content:center;width:34px;height:34px;border-radius:50%;background:var(--accent);color:var(--accent-text);font-size:.85rem;flex:none}
.spotify-hint{color:var(--warn);font-size:.9rem;margin:6px 2px 0}
.candidate .meta{font-size:.9rem;margin:6px 2px 0;overflow-wrap:anywhere}
.candidate .meta span{color:var(--muted)}
.search{display:inline-block;margin:0}
button,.btn{font:inherit;border-radius:10px;border:1px solid var(--border);background:var(--card);color:var(--text);padding:9px 14px;cursor:pointer;text-decoration:none;display:inline-block}
button.primary{background:var(--accent);color:var(--accent-text);border-color:var(--accent);font-weight:600}
button:disabled{opacity:.45;cursor:not-allowed}
.actions{display:flex;gap:8px;flex-wrap:wrap}
.actions button{flex:1 1 130px}
.paste{display:flex;gap:8px;flex-wrap:wrap}
.paste label{flex:1 0 100%;font-size:.88rem;color:var(--muted)}
.paste input{flex:1 1 200px;min-width:0;font:inherit;padding:9px 10px;border-radius:10px;border:1px solid var(--border);background:var(--bg);color:var(--text)}
.status{margin:0;font-size:.9rem;min-height:1.2em}
.status.ok{color:var(--accent)}.status.error{color:var(--error)}
a{color:var(--accent)}
.error-list{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:6px 14px;font-size:.92rem}
.error-list p{margin:8px 0;overflow-wrap:anywhere}
footer{margin:32px 0 8px;color:var(--muted);font-size:.85rem}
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
  addEventListener('message',e=>{
    if(e.origin!==SPOTIFY||!e.data||typeof e.data!=='object')return;
    const f=frameOf(e.source),d=e.data,p=d.payload||{};
    if(!f)return;
    if(d.type==='ready'){
      e.source.postMessage({command:'load_complete_ack'},SPOTIFY);f.dataset.ready='1';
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
const CATALOGS=JSON.parse(document.getElementById('i18n').textContent);
const LANGS=['en','de'];
let lang='en';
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
}
document.addEventListener('click',ev=>{
  const b=ev.target.closest('[data-lang-switch] button[data-lang]');if(b)setLang(b.dataset.lang,true);
});
// ---- decisions
let state={};
function spotifyId(text){
  text=(text||'').trim();
  let m=text.match(/open\.spotify\.com\/(?:intl-[a-z-]+\/)?track\/([A-Za-z0-9]{22})/);
  if(m)return m[1];
  m=text.match(/^spotify:track:([A-Za-z0-9]{22})$/);
  if(m)return m[1];
  return SPOTIFY_ID.test(text)?text:null;
}
function banner(on,key){const b=document.getElementById('banner');b.style.display=on?'block':'none';if(key)setI18n(b,key)}
function setStatus(st,cls,key,params){
  st.className='status'+(cls?' '+cls:'');
  st.textContent='';
  if(key){const s=document.createElement('span');setI18n(s,key,params);st.appendChild(s)}
}
async function load(){
  try{const r=await fetch('/api/decisions');if(!r.ok)throw new Error(r.status);state=await r.json();banner(false)}
  catch(e){banner(true,'page.banner_server_down')}
  render();
}
async function send(id,action,sid){
  const body={music_id:id,action:action};if(sid)body.spotify_id=sid;
  try{
    const r=await fetch('/api/decision',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const j=await r.json();
    if(!r.ok)throw new Error(j.error||r.status);
    state[id]=j.entry;banner(false);render();return true;
  }catch(e){
    const k=document.querySelector('[data-id="'+id+'"] .status');
    if(k)setStatus(k,'error','page.status_not_saved',{message:e.message});
    return false;
  }
}
function render(){
  let n=0;
  document.querySelectorAll('article.card').forEach(k=>{
    const e=state[k.dataset.id],st=k.querySelector('.status');
    k.classList.remove('adding','skipped');
    if(e&&e.action==='add'){k.classList.add('adding');setStatus(st,'ok','page.status_will_add',{id:e.spotify_id});n++;undoLink(st,k.dataset.id)}
    else if(e&&e.action==='skip'){k.classList.add('skipped');setStatus(st,'','page.status_skipped');n++;undoLink(st,k.dataset.id)}
    else setStatus(st,'');
  });
  document.querySelectorAll('.row[data-id]').forEach(z=>{
    const e=state[z.dataset.id],gone=e&&e.action==='skip',b=z.querySelector('button');
    if(!b)return;
    z.classList.toggle('gone',!!gone);
    setI18n(b,gone?'page.btn_add_after_all':'page.btn_not_this');
    b.dataset.action=gone?'reset':'skip';
  });
  const z=document.getElementById('decided');if(z)z.textContent=n;
}
function undoLink(st,id){
  st.appendChild(document.createTextNode(' '));
  const a=document.createElement('a');a.href='#';setI18n(a,'page.undo');
  a.onclick=ev=>{ev.preventDefault();send(id,'reset')};st.appendChild(a);
}
// Load Spotify players only on click: ~600 players at once got 429 from Spotify (observed 2026-12-06).
const SPOTIFY_WAIT=10000;
function loadSpotify(slot,sid,autoplay){
  const button=slot.querySelector('.spotify-load');if(button)button.remove();
  const old=slot.querySelector('.spotify-hint');if(old)old.remove();
  let ifr=slot.querySelector('iframe');
  if(!ifr){ifr=document.createElement('iframe');ifr.dataset.i18nAttr='title:page.spotify_frame_title';ifr.title=tr('page.spotify_frame_title');slot.prepend(ifr)}
  ifr.allow='autoplay; encrypted-media';
  ifr.dataset.ready='';ifr.dataset.autoplay=autoplay?'1':'';
  ifr.src='https://open.spotify.com/embed/track/'+sid;
  clearTimeout(ifr._watch);
  ifr._watch=setTimeout(()=>{
    if(ifr.dataset.ready||slot.querySelector('.spotify-hint'))return;
    const p=document.createElement('p');p.className='spotify-hint';setI18n(p,'page.spotify_hint');
    slot.appendChild(p);
  },SPOTIFY_WAIT);
}
function choose(card,sid){loadSpotify(card.querySelector('.candidate-slot'),sid,false)}
document.addEventListener('click',ev=>{
  const s=ev.target.closest('button.spotify-load');if(!s)return;
  loadSpotify(s.closest('.candidate-slot'),s.dataset.sid,true);
});
document.addEventListener('click',async ev=>{
  const b=ev.target.closest('button[data-action]');if(!b)return;
  const card=b.closest('[data-id]'),id=card.dataset.id,action=b.dataset.action;
  if(action==='add')await send(id,action,card.dataset.candidate);
  else if(action==='paste'){
    const field=card.querySelector('input'),sid=spotifyId(field.value),st=card.querySelector('.status');
    if(!sid){setStatus(st,'error','page.status_not_track_link');return}
    card.dataset.candidate=sid;choose(card,sid);
    if(await send(id,'add',sid))field.value='';
  }
  else await send(id,action);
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
setLang(chooseLang(),false);
setVolume(volume,false);
load();
"""


def i(key, **params):
    """Attributes that mark a node as catalog text (the client re-renders it in the chosen language)."""
    out = f' data-i18n="{e(key)}"'
    if params:
        out += f' data-i18n-params="{e(json.dumps(params, ensure_ascii=False))}"'
    return out


def x(key, lang="en", **params):
    """The escaped text itself, in the page's server-side language."""
    return e(t(key, lang=lang, **params))


def duration_text(s):
    return f"{int(s)} s" if isinstance(s, (int, float)) else ""


def tiktok_head(item, lang="en"):
    tt = item["tiktok"]
    cover = (f'<img src="/cover/{e(item["music_id"])}.jpg" alt="" loading="lazy" onerror="this.replaceWith(Object.assign('
             f'document.createElement(\'div\'),{{className:\'placeholder\'}}))">'
             if tt.get("cover_file") else '<div class="placeholder"></div>')
    meta = " · ".join(v for v in (tt.get("authorName"), duration_text(tt.get("duration"))) if v)
    if tt.get("title"):
        title = f'<h3>{e(tt["title"])}</h3>'
    else:
        title = f'<h3{i("page.untitled")}>{x("page.untitled", lang)}</h3>'
    return (f'<div class="head">{cover}<div>{title}<p>{e(meta)}</p>'
            f'<p><a href="https://www.tiktok.com/music/x-{e(item["music_id"])}" target="_blank" rel="noopener"'
            f'{i("page.sound_on_tiktok")}>{x("page.sound_on_tiktok", lang)}</a></p></div></div>')


def audio_player(item, lang="en"):
    if item.get("tiktok") and item["tiktok"].get("audio_file"):
        return f'<audio controls preload="none" src="/audio/{e(item["music_id"])}.mp3"></audio>'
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


def candidate_block(item, lang="en"):
    k = item.get("candidate")
    if k:
        sid = e(k["spotify_id"])
        if k.get("title"):
            title = f'<b>{e(k["title"])}</b>'
        else:
            title = f'<b{i("page.title_not_loaded")}>{x("page.title_not_loaded", lang)}</b>'
        rest = " · ".join(v for v in (", ".join(k.get("artists") or []), k.get("album"),
                                      str(k["year"]) if k.get("year") else None) if v)
        return (f'<div class="candidate candidate-slot"><button type="button" class="spotify-load" data-sid="{sid}">'
                f'<span class="play-icon" aria-hidden="true">▶</span><span{i("page.spotify_play")}>{x("page.spotify_play", lang)}</span></button>'
                f'<p class="meta">{title}<br><span>{e(rest)}</span><br>'
                f'<a href="https://open.spotify.com/track/{sid}" target="_blank" rel="noopener"'
                f'{i("page.spotify_open")}>{x("page.spotify_open", lang)}</a></p></div>')
    parts = '<div class="candidate-slot"></div>'
    if item.get("search_url"):
        parts += (f'<p class="search"><a class="btn" href="{e(item["search_url"])}" target="_blank" rel="noopener"'
                  f'{i("page.spotify_search")}>{x("page.spotify_search", lang)}</a></p>')
    return parts


def card(item, siblings=1, lang="en"):
    k = item.get("candidate")
    sid = e(k["spotify_id"]) if k else ""
    add_disabled = "" if k else " disabled"
    note = (f'<p class="siblings"{i("page.siblings", count=siblings)}>{x("page.siblings", lang, count=siblings)}</p>'
            if siblings > 1 else "")
    return (
        f'<article class="card" data-id="{e(item["music_id"])}" data-candidate="{sid}">'
        f'{tiktok_head(item, lang)}{audio_player(item, lang)}{reason_text(item, lang)}{note}{candidate_block(item, lang)}'
        f'<div class="actions"><button class="primary" data-action="add"{i("page.btn_add")}{add_disabled}>{x("page.btn_add", lang)}</button>'
        f'<button data-action="skip"{i("page.btn_skip")}>{x("page.btn_skip", lang)}</button></div>'
        f'<div class="paste"><label{i("page.paste_label")}>{x("page.paste_label", lang)}</label>'
        f'<input type="text" placeholder="{x("page.paste_placeholder", lang)}" data-i18n-attr="placeholder:page.paste_placeholder" '
        f'inputmode="url" autocomplete="off">'
        f'<button data-action="paste"{i("page.btn_paste")}>{x("page.btn_paste", lang)}</button></div>'
        f'<p class="status"></p></article>'
    )


def exact_row(item, already_in=False, lang="en"):
    tt, k = item["tiktok"], item["candidate"]
    if already_in:
        end = f'<span class="muted"{i("page.exact_in_playlist")}>{x("page.exact_in_playlist", lang)}</span>'
    else:
        end = f'<button data-action="skip"{i("page.btn_not_this")}>{x("page.btn_not_this", lang)}</button>'
    return (f'<div class="row" data-id="{e(item["music_id"])}"><div class="pair"><div class="tt"><b>{e(tt.get("title") or "")}</b>'
            f' · {e(tt.get("authorName") or "")}</div>'
            f'<div class="sp">Spotify: {e(k.get("title") or "")} · {e(", ".join(k.get("artists") or []))}</div></div>'
            f'{end}</div>')


def p_muted(key, lang, **params):
    return f'<p class="muted"{i(key, **params)}>{x(key, lang, **params)}</p>'


def build_page(classification, added=None, lang="en"):
    """added: Spotify ids the tool has already written to the playlist (<data>/added.json).
    lang: language of the server-side text (the client switches it by itself)."""
    added = set(added or ())
    by = {c: [item for item in classification if item["category"] == c] for c in CATEGORIES}
    counts = {c: len(v) for c, v in by.items()}
    groups = {g: [] for g in GROUPS}
    for item in by["check"]:
        groups[group_of(item, added)].append(item)
    suggestions = Counter((item.get("candidate") or {}).get("spotify_id") for item in by["check"])
    open_count = counts["check"] + counts["unknown"] - len(groups["in_playlist"])
    exact_in = bool(by["exact"]) and all((item.get("candidate") or {}).get("spotify_id") in added for item in by["exact"])

    def chip(count, key):
        return f'<span class="chip"><b>{count}</b> <span{i(key)}>{x(key, lang)}</span></span>'

    chips = (chip(counts["exact"], "page.chip_added" if exact_in else "page.chip_auto")
             + chip(counts["check"], "page.chip_to_decide") + chip(counts["unknown"], "page.chip_no_song")
             + chip(counts["unavailable"], "page.chip_unavailable")
             + f'<span class="chip"><span{i("page.chip_decided")}>{x("page.chip_decided", lang)}</span> <b id="decided">0</b> '
               f'<span{i("page.chip_of", total=open_count)}>{x("page.chip_of", lang, total=open_count)}</span></span>')
    switch = "".join(f'<button type="button" data-lang="{code}" aria-pressed="{"true" if code == lang else "false"}">{code.upper()}</button>'
                     for code in LANGUAGES)
    parts = [f'<div class="topbar"><h1{i("page.title")}>{x("page.title", lang)}</h1>'
             f'<div class="lang-switch" data-lang-switch role="group" aria-label="{x("page.lang_label", lang)}" '
             f'data-i18n-attr="aria-label:page.lang_label">{switch}</div></div>'
             + p_muted("page.intro", lang, count=len(classification)),
             f'<div class="counters">{chips}</div><div id="banner" role="status"></div>']

    title_key = "page.exact_added_" if exact_in else "page.exact_auto_"
    parts.append(f'<h2{i(title_key + "title")}>{x(title_key + "title", lang)}</h2>' + p_muted(title_key + "text", lang))
    exact_list = '<div class="list">' + "".join(
        exact_row(item, (item.get("candidate") or {}).get("spotify_id") in added, lang) for item in by["exact"]) + "</div>"
    if not by["exact"]:
        parts.append(p_muted("page.none", lang))
    elif exact_in:  # already done: collapsed, so the decisions stay on top
        parts.append(f'<details class="group"><summary{i("page.show_all", count=counts["exact"])}>'
                     f'{x("page.show_all", lang, count=counts["exact"])}</summary>{exact_list}</details>')
    else:
        parts.append(exact_list)

    parts.append(f'<h2{i("page.decide_title")}>{x("page.decide_title", lang)}</h2>' + p_muted("page.decide_text", lang))
    if not by["check"]:
        parts.append(p_muted("page.none", lang))
    for key in GROUPS:
        items = keep_same_together(groups[key])
        if not items:
            continue
        inner = '<div class="grid">' + "".join(
            card(item, suggestions[(item.get("candidate") or {}).get("spotify_id")] if item.get("candidate") else 1, lang)
            for item in items) + "</div>"
        title, text = f"page.group_{key}_title", f"page.group_{key}_text"
        if key == "in_playlist":
            parts.append(f'<details class="group"><summary><span{i(title)}>{x(title, lang)}</span> ({len(items)})</summary>'
                         f'{p_muted(text, lang)}{inner}</details>')
        else:
            parts.append(f'<h3 class="group"><span{i(title)}>{x(title, lang)}</span> <span class="count">{len(items)}</span></h3>'
                         f'{p_muted(text, lang)}{inner}')

    unknown = sorted(by["unknown"], key=is_generic)  # stable: own title first, then just "original sound"
    parts.append(f'<h2{i("page.no_song_title")}>{x("page.no_song_title", lang)}</h2>' + p_muted("page.no_song_text", lang))
    parts.append('<div class="grid">' + "".join(card(item, 1, lang) for item in unknown) + "</div>"
                 if unknown else p_muted("page.none", lang))

    parts.append(f'<h2{i("page.unavailable_title")}>{x("page.unavailable_title", lang)}</h2>')
    if by["unavailable"]:
        parts.append('<div class="error-list">' + "".join(
            f'<p><b>{e(item["music_id"])}</b>: {reason_text(item, lang, "span")} '
            f'<a href="https://www.tiktok.com/music/x-{e(item["music_id"])}" target="_blank" rel="noopener"'
            f'{i("page.open_on_tiktok")}>{x("page.open_on_tiktok", lang)}</a></p>'
            for item in by["unavailable"]) + "</div>")
    else:
        parts.append(p_muted("page.none", lang))

    parts.append(f'<footer><span{i("page.footer_intro")}>{x("page.footer_intro", lang)}</span> <code>{e(COMMAND)} add</code> '
                 f'<span{i("page.footer_after")}>{x("page.footer_after", lang)}</span></footer>')

    def fill(value):
        # the browser does not know the platform, so {command} is filled in here
        if isinstance(value, dict):
            return {form: text.replace("{command}", COMMAND) for form, text in value.items()}
        return value.replace("{command}", COMMAND)

    # both catalogs, only what the page needs; "<" is escaped so a text can never end the script element
    texts = {code: {k: fill(v) for k, v in subset(code, ("page.", "reason.")).items() if not k.startswith("page.cli_")}
             for code in LANGUAGES}
    catalogs = json.dumps(texts, ensure_ascii=False).replace("<", "\\u003c")
    return ('<!doctype html>'
            f'<html lang="{e(lang)}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="color-scheme" content="light dark"><title{i("page.title")}>{x("page.title", lang)}</title>'
            f'<style>{CSS}</style><script>{PLAYBACK_JS}</script></head><body>'
            f'<div class="volume" role="group" aria-label="{x("page.volume_group", lang)}" data-i18n-attr="aria-label:page.volume_group">'
            f'<label for="volume"{i("page.volume_label")}>{x("page.volume_label", lang)}</label>'
            '<input id="volume" type="range" min="0" max="100" step="1" value="100">'
            '<output id="volume-value" for="volume">100 %</output></div>'
            f'<div class="page">{"".join(parts)}</div>'
            f'<script type="application/json" id="i18n">{catalogs}</script><script>{JS}</script></body></html>')


def main(argv=None):
    classification = read_json(data_dir() / "classification.json")
    if classification is None:
        print(t("page.cli_missing_classification", path=data_dir() / "classification.json"), file=sys.stderr)
        return 1
    target = page_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    added = set((read_json(data_dir() / "added.json") or {}).keys())
    write_text_atomic(target, build_page(classification, added))
    print(t("page.cli_written", path=target))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

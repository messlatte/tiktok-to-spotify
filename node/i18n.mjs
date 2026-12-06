// Messages in English and German for the Node scripts. Reads the same catalogs as the Python side
// (tiktok_to_spotify/locales/<lang>/<area>.json, key "<area>.<name>"); see tiktok_to_spotify/i18n.py.
// Language: --lang <en|de>, then TTS_LANG (the Python command line sets it), then LC_ALL / LC_MESSAGES / LANG,
// then the locale Node reports, then English.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const LANGUAGES = ["en", "de"];
// How the user starts the tool from the repository folder (README: Install); texts use {command}.
// Git Bash and MSYS on Windows set MSYSTEM: there the sh starter works, and the shell would eat a backslash.
export const COMMAND = process.platform === "win32" && !process.env.MSYSTEM ? ".\\tiktok-to-spotify.cmd" : "./tiktok-to-spotify";
const LOCALES = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "tiktok_to_spotify", "locales");
const catalogs = {};

export function normalize(tag) {
  if (typeof tag !== "string" || !tag.trim()) return null;
  const head = tag.trim().replace(/-/g, "_").split(".")[0].split("_")[0].toLowerCase();
  if (LANGUAGES.includes(head)) return head;
  if (head === "german") return "de";
  if (head === "english") return "en";
  return null;
}

export function detectLanguage(argv = process.argv, env = process.env) {
  const i = argv.indexOf("--lang");
  const fromArg = i >= 0 ? normalize(argv[i + 1]) : null;
  if (fromArg) return fromArg;
  for (const name of ["TTS_LANG", "LC_ALL", "LC_MESSAGES", "LANG"]) {
    const lang = normalize(env[name]);
    if (lang) return lang;
  }
  let intl = null;
  try { intl = Intl.DateTimeFormat().resolvedOptions().locale; } catch { /* no Intl */ }
  return normalize(intl) || "en";
}

export function catalog(lang) {
  if (!catalogs[lang]) {
    const merged = {};
    const folder = path.join(LOCALES, lang);
    for (const file of fs.readdirSync(folder).filter((f) => f.endsWith(".json")).sort()) {
      const area = file.slice(0, -5);
      for (const [name, value] of Object.entries(JSON.parse(fs.readFileSync(path.join(folder, file), "utf-8")))) {
        merged[`${area}.${name}`] = value;
      }
    }
    catalogs[lang] = merged;
  }
  return catalogs[lang];
}

let current = null;
export function setLanguage(lang) { current = lang; }
export function language() { return current || (current = detectLanguage()); }

// t("metadata.stop_captcha", { count: 3 }): {name} placeholders; {one, other} objects are picked by count.
export function t(key, params = {}, lang = language()) {
  params = { command: COMMAND, ...params };
  let value = catalog(lang)[key];
  if (value === undefined && lang !== "en") value = catalog("en")[key];
  if (value === undefined) return key;
  if (value && typeof value === "object") value = params.count === 1 && "one" in value ? value.one : value.other ?? "";
  return String(value).replace(/\{(\w+)\}/g, (m, name) => (name in params ? String(params[name]) : m));
}

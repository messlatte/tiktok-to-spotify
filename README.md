# tiktok-to-spotify

[Deutsch](README.de.md)

You saved hundreds of sounds on TikTok and want the songs behind them in a Spotify playlist. Most tools search
Spotify for the title and take the first hit. That gives you the slowed version instead of the sped-up one, the
remix instead of the original, or a cover by someone else.

This tool adds a song on its own only when it is the same recording: TikTok itself links the sound to a Spotify
track, and title, version and artist match. For everything else you listen to the TikTok clip next to the Spotify
suggestion on a local page and decide. Nothing goes into your playlist until you have seen the list and said yes.

## Before you start: the risks

- **TikTok's terms.** To learn which song a sound is, the tool opens each sound's public page on tiktok.com in a
  headless browser and reads what the page loads. TikTok's Terms of Service forbid extracting data from the
  platform with automated software that TikTok has not approved (section 4.5 in the EEA version of July 2026; other
  regions may number it differently). Using this tool breaks that rule. TikTok could block your IP address for a
  while. You use it at your own risk.
- **Spotify's terms.** The tool also reads the public Spotify page of each suggested track, one page per second.
  Spotify's rules for users forbid collecting information from Spotify with automated means as well.
- **No tricks.** The tool doesn't log in to TikTok, uses none of your cookies, doesn't hide that it is a headless
  browser and doesn't solve captchas. If TikTok shows a captcha, the run stops. Start it again a few hours later and
  it carries on where it stopped. Please don't add stealth plugins or captcha solvers to it.

This project has nothing to do with TikTok or Spotify.

## What you need

- **Your TikTok data export** in JSON format. In the TikTok app: Profile → ☰ → Settings and privacy → Account →
  Download your data. Choose JSON, request the data and download the file when TikTok has it ready (this can take a
  few hours to a few days).
- **Spotify Premium.** You need your own Spotify developer app, and Spotify only runs such apps for owners with
  Premium. A shared app for everyone isn't possible: in Development Mode an app allows at most five users. The setup
  walks you through creating yours; it takes about five minutes.
- **Python 3.9 or newer** and **Node.js 18 or newer.**
- **Google Chrome**, or the browser Playwright installs (`npx playwright install chromium`).

It runs on Windows, macOS and Linux.

## Install

```sh
git clone https://github.com/messlatte/tiktok-to-spotify.git
cd tiktok-to-spotify
npm install
./tiktok-to-spotify check
```

On Windows, type `.\tiktok-to-spotify.cmd` wherever this README says `./tiktok-to-spotify`.

`check` tells you whether Python, Node.js, Playwright and a browser are there.

## Use

**1. Read your export and look up each sound.**

```sh
./tiktok-to-spotify ~/Downloads/user_data_tiktok.zip
```

You can pass the .zip, the unpacked folder or the JSON file. The tool waits four to eight seconds between sounds, so
a thousand saved sounds take a few hours. You can stop it any time with Ctrl+C; the next run skips what it already
has. When it's done, the review page opens in your browser.

**2. Decide on the review page.** It runs on your computer only (`http://127.0.0.1:8765`). Exact matches are at the
top and go in unless you press “Not this one”. Below that, the sounds you need to decide on are sorted into
groups, the likely matches first. Play the TikTok clip, load the Spotify player next to it, then choose Add or Skip.
If you know the right song, paste its Spotify link. Your choices are saved as you go, so you can close the page and
come back with `./tiktok-to-spotify review`.

**3. Set up your Spotify app (once).**

```sh
./tiktok-to-spotify setup
```

Five steps, each one checked before the next: Premium, the developer dashboard, creating the app with the exact
redirect address, pasting the Client ID, and a test login.

**4. Add the songs.**

```sh
./tiktok-to-spotify add
```

First you see a dry run: which songs would go into which playlist. Only after you answer yes does anything get
written. The playlist is called “TikTok favorites” (change it with `--playlist "Name"`). Songs that are already in
it, or that an earlier run added, are not added again.

Spotify sometimes creates a new playlist as public even though the tool asks for a private one. If that happens, the
tool tells you; open the playlist in Spotify and choose “Make private”.

## Commands

| Command | What it does |
|---|---|
| `./tiktok-to-spotify <export>` | Read the export, look up every sound, sort them and open the review page |
| `./tiktok-to-spotify review` | Open the review page again (`--stop` ends its background server) |
| `./tiktok-to-spotify setup` | Set up your own Spotify app, step by step |
| `./tiktok-to-spotify add` | Show what would be added, then add it after you confirm (`--apply` skips the question, `--max N` limits the number) |
| `./tiktok-to-spotify login` | Log in to Spotify again |
| `./tiktok-to-spotify status` | Show what's done and what comes next |
| `./tiktok-to-spotify check` | Check Python, Node.js, Playwright and the browser |

Options for the first command: `--refetch` looks up every sound again, `--accept-missing` keeps going after three
sounds in a row without data (if they really were deleted), `--no-browser` doesn't open the page.

## Language

Messages are in English or German. The tool follows your system language; `--lang en` or `--lang de` overrides it,
and so does the environment variable `TTS_LANG`. The review page follows your browser's language and has a switch in
the top corner.

## Where your data stays

Everything stays on your computer. The `data` folder in this directory holds your saved sounds, the TikTok clips,
the covers and your decisions; git ignores it. Your Spotify login is kept outside the folder, so it can't end up in a
commit by accident:

- Windows: `%LOCALAPPDATA%\tiktok-to-spotify\spotify_token.json`
- macOS: `~/Library/Application Support/tiktok-to-spotify/spotify_token.json`
- Linux: `$XDG_STATE_HOME/tiktok-to-spotify/` or `~/.local/state/tiktok-to-spotify/`

The Client ID of your Spotify app goes into `.env`, which git ignores as well. The login uses PKCE, so there is no
client secret to keep.

Network traffic: the tool talks to tiktok.com (one sound page at a time), open.spotify.com (the suggested tracks)
and the Spotify Web API (your login and your playlist). The review page loads the Spotify player only when you click
it.

## Tests

```sh
pip install -r requirements-dev.txt
python -m pytest
npm test
```

The tests run against local fakes of TikTok and Spotify and never touch the real services.

## Licence

MIT, see [LICENSE](LICENSE). Parts of the export reader come from SoundCache (MIT); details in
[THIRD_PARTY.md](THIRD_PARTY.md).

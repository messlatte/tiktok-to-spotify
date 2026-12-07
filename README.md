# tiktok-to-spotify

[Deutsch](README.de.md)

You saved hundreds of sounds on TikTok and want the songs behind them in a Spotify playlist. Most tools search
Spotify for the title and take the first hit, which is often a different recording: a slowed version when you saved
the sped-up one, or a remix of the original.

This tool adds a song by itself only when everything points to the same recording: it is an official TikTok sound
(a song from TikTok's music library) that TikTok links to a Spotify track, the titles match including the version, and at least one artist is the same.
For every other sound you listen to the TikTok clip next to the Spotify suggestion on a local page and decide.
Nothing goes into your playlist until you have seen the list and said yes.

## Before you start: the risks

To find out which song a sound is, the tool opens the public page of each sound on tiktok.com in a headless browser
and reads what the page loads. TikTok's Terms of Service forbid extracting data from the platform with automated
software that TikTok has not approved (section 4.5 in the EEA version of July 2026; other regions may number it
differently). Using this tool breaks that rule, and TikTok could block your IP address for a while. You use it at
your own risk.

The tool also reads the public Spotify page of each suggested track, one page per second. Spotify's User Guidelines
forbid crawling and scraping Spotify to collect information, so this part breaks a rule too.

The tool doesn't log in to TikTok, doesn't use your cookies, doesn't hide that it is a headless browser and doesn't
solve captchas. If TikTok shows a captcha, the run stops. Start it again a few hours later and it carries on where it
stopped. Please don't add stealth plugins or captcha solvers to it.

This project is not affiliated with TikTok or Spotify.

## What you need

- Your TikTok data export in JSON format. In the TikTok app, go to Profile → ☰ → Settings and privacy → Account →
  Download your data. Choose JSON, request the data and download the file once TikTok has it ready, which can take
  a few hours to a few days.
- Spotify Premium. You need your own Spotify developer app, and Spotify only runs such apps for owners with Premium.
  One shared app for everybody won't work, because an app in Development Mode allows at most five users. The setup
  walks you through creating yours in about five minutes.
- Python 3.9 or newer and Node.js 18 or newer.
- Google Chrome, or the browser Playwright installs (`npx playwright install chromium`).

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

### 1. Read your export and look up each sound

```sh
./tiktok-to-spotify ~/Downloads/user_data_tiktok.zip
```

You can pass the .zip, the unpacked folder or the JSON file. The tool waits four to eight seconds between sounds, so
a thousand saved sounds take a few hours. You can stop it any time with Ctrl+C, and the next run skips what it already
has. When it's done, the review page opens in your browser.

### 2. Decide on the review page

The page runs on your computer only (`http://127.0.0.1:8765`). Exact matches go in unless you press "Leave out" under
"Exact matches". The sounds you decide on are sorted into groups, with the likely matches first, and come one at a time.
Play the TikTok clip, click "Play Spotify preview" next to it, then choose Add or Skip (keys A and S; Z undoes the
last choice). If you know the right song, paste its Spotify link under "Other song…". Each choice is saved right away, so you can close the page and come back later with
`./tiktok-to-spotify review`. You can also double-click "Open review page.cmd" (Windows) or
"Open review page.command" (macOS).

### 3. Set up your Spotify app (once)

```sh
./tiktok-to-spotify setup
```

The setup has five steps: Premium, the developer dashboard, creating the app with the exact redirect address, pasting
the Client ID (the tool checks that it has the right form) and a test login that checks the whole setup.

### 4. Add the songs

```sh
./tiktok-to-spotify add
```

First you get a dry run that shows which songs would go into which playlist. Nothing is written until you answer
yes. Songs that are already in the playlist are not added again, and neither are songs an earlier run added to
it that you have removed since.

The playlist is called "TikTok favorites". Use `--playlist "Name"` for another one. Without `--playlist`, the tool
keeps adding to the playlist it used last, even if you renamed it in Spotify.

The tool asks Spotify to keep the new playlist off your profile. Apps can't create a fully private playlist, though:
anyone with the link can open it. To change that, open the playlist in Spotify and choose "Make private". If Spotify
shows it on your profile anyway, the tool tells you.

## Commands

| Command | What it does |
|---|---|
| `./tiktok-to-spotify <export>` | Read the export, look up every sound, sort them and open the review page |
| `./tiktok-to-spotify review` | Open the review page again (`--stop` ends its background server) |
| `./tiktok-to-spotify setup` | Set up your own Spotify app, step by step |
| `./tiktok-to-spotify add` | Show what would be added, then add it after you confirm (`--apply` skips the question, `--max N` limits the number, `--playlist "Name"` picks another playlist) |
| `./tiktok-to-spotify login` | Log in to Spotify again |
| `./tiktok-to-spotify status` | Show what's done and what comes next |
| `./tiktok-to-spotify check` | Check Python, Node.js, Playwright and the browser |

Options for the first command: `--refetch` looks up every sound again, `--accept-missing` keeps going after three
sounds in a row without data (if they really were deleted), and `--no-browser` doesn't open the page.

## Language

Messages are in English or German. The tool follows your system language unless you pass `--lang en` or `--lang de`
or set the environment variable `TTS_LANG`. The review page follows your browser's language and has a switch at the
top.

## Where your data is kept

The tool keeps everything on your computer. The `data` folder in this directory holds your saved sounds, the TikTok
clips, the covers and your decisions, and git ignores it. Your Spotify login is stored outside the folder, so it
can't end up in a commit by accident:

- Windows: `%LOCALAPPDATA%\tiktok-to-spotify\spotify_token.json`
- macOS: `~/Library/Application Support/tiktok-to-spotify/spotify_token.json`
- Linux: `$XDG_STATE_HOME/tiktok-to-spotify/` or `~/.local/state/tiktok-to-spotify/`

The Client ID of your Spotify app goes into `.env`, which git ignores as well. The login uses PKCE, so there is no
client secret to keep safe.

The tool connects to tiktok.com and TikTok's media servers (one sound page with its clip and cover at a time),
open.spotify.com (the suggested tracks), and Spotify's login and Web API (your playlist). The review page loads the
Spotify player only when you click it.

## Tests

```sh
pip install -r requirements-dev.txt
python -m pytest
npm test
```

The tests run against local fakes of TikTok and Spotify and never contact the real services.

## License

MIT, see [LICENSE](LICENSE). Parts of the export reader come from SoundCache (MIT); details are in
[THIRD_PARTY.md](THIRD_PARTY.md).

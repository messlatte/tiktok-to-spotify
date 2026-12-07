# tiktok-to-spotify

[Deutsch](README.de.md)

You saved hundreds of sounds on TikTok and want the songs behind them on Spotify. Most tools search
Spotify for the title and take the first hit, which is often a different recording: a slowed version when you saved
the sped-up one, or a remix of the original.

This tool adds a song by itself only when everything points to the same recording: it is an official TikTok sound
(a song from TikTok's music library) that TikTok links to a Spotify track, the titles match including the version, and at least one artist is the same.
For every other sound you listen to the TikTok clip next to the Spotify suggestion on a local page and decide.
Nothing goes into your Liked Songs or a playlist until you have seen the list and said yes.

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
- Spotify Premium, if the tool should save the songs for you (to your Liked Songs or a playlist). For that you need
  your own Spotify developer app, and Spotify only runs such apps for owners with Premium. One shared app for
  everybody won't work, because an app in Development Mode allows at most five users. The setup walks you through
  creating yours in about five minutes. If you only want a list and save the songs yourself, you need neither
  Premium nor a developer app.
- Python 3.10 or newer. Download it from [python.org/downloads](https://www.python.org/downloads/). On Windows, tick
  "Add python.exe to PATH" in the installer.
- Google Chrome or Microsoft Edge. Most computers have one of them. If you have neither, one command installs a
  browser for the tool (see Install).

It runs on Windows, macOS and Linux.

## Install

Open a terminal (on Windows "Terminal" or "Command Prompt" from the Start menu, on a Mac "Terminal") and run this one
line:

```sh
pip install tiktok-to-spotify
```

Then run `tiktok-to-spotify <your-export.zip>`. If your system says `pip` is unknown, use
`python -m pip install tiktok-to-spotify` instead (on Windows `py -m pip install tiktok-to-spotify`).

`tiktok-to-spotify check` shows whether Python, Playwright and a browser are there. If it finds no browser, run the
command it prints once. It looks like `python -m playwright install chromium`, with the path of the Python that runs
the tool.

To update later, run `pip install --upgrade tiktok-to-spotify`. To remove the tool, run
`pip uninstall tiktok-to-spotify`.

The examples below write `./tiktok-to-spotify`. After `pip install`, type `tiktok-to-spotify` instead. If you
work from a folder of this project (see below) on Windows, type `.\tiktok-to-spotify.cmd`.

### From source

Clone the project or download the ZIP from GitHub and unpack it, then install it from its folder:

```sh
git clone https://github.com/messlatte/tiktok-to-spotify.git
cd tiktok-to-spotify
pip install -e .
```

An existing `.env` file and `data` folder in the project folder are still used.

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
"Exact matches". You see the other sounds one at a time, sorted into groups with the likely matches first.
Play the TikTok clip, click "Play Spotify preview" next to it, then choose Add or Skip (keys A and S; Z undoes the
last choice). If you know the right song, paste its Spotify link under "Other song…". Each choice is saved right away, so you can close the page and come back later with
`./tiktok-to-spotify review`. You can also double-click "Open review page.cmd" (Windows) or
"Open review page.command" (macOS).

### 3. Choose where songs go and set up your Spotify app (once)

```sh
./tiktok-to-spotify setup
```

The setup first asks where matched songs should go:

1. Your Liked Songs (the default).
2. A playlist. Type a new name and the tool creates it, or the name of one of your playlists to add to that one.
3. Just show me. The tool writes nothing to Spotify. On the review page, click “Play Spotify preview” and then
   “Save on Spotify” (⊕) in Spotify's player. If you aren't logged in to Spotify in that browser, the button opens
   the song on Spotify, where you save it. `add` prints the list with links.

For 1 and 2 you need your own Spotify developer app, and the account that owns it needs Premium (an app allows at
most five users). 3 needs neither, and the setup ends right after this question. With 1 and 2 the tool shows you
the list and asks before it saves anything; `add --apply` skips that question.

For 1 and 2 the setup then has five steps: Premium, the developer dashboard, creating the app with the exact redirect
address, pasting the Client ID (the tool checks that it has the right form) and a test login that checks the whole
setup. Your choice is saved as `SAVE_TO` in your settings file (`liked`, `playlist` or `show`). To change it, run `setup` again;
its test login asks Spotify for the permissions the new choice needs (Liked Songs and playlists need different ones).

### 4. Add the songs

```sh
./tiktok-to-spotify add
```

First you get a dry run that shows which songs would be added. Nothing is written until you answer yes (`--apply`
skips the question). Songs that
are already there are not added again, and neither are songs an earlier run added that you have removed since.

With Liked Songs, read the list carefully before you say yes. The tool can't remove the songs again for you, and the
new ones mix with the songs already in your Liked Songs. To keep them apart, choose a playlist.

The playlist is called "TikTok favorites" unless you named it in the setup. `--playlist "Name"` adds to another
playlist for one run, even if you chose Liked Songs. Without `--playlist`, the tool keeps adding to the playlist it
used last, even if you renamed it in Spotify.

The tool asks Spotify to keep the new playlist off your profile. Apps can't create a fully private playlist, though:
anyone with the link can open it. To change that, open the playlist in Spotify and choose "Make private". If Spotify
shows it on your profile anyway, the tool tells you.

## Commands

| Command | What it does |
|---|---|
| `./tiktok-to-spotify <export>` | Read the export, look up every sound, sort them and open the review page |
| `./tiktok-to-spotify review` | Open the review page again (`--stop` ends its background server) |
| `./tiktok-to-spotify setup` | Choose where songs go and set up your own Spotify app, step by step |
| `./tiktok-to-spotify add` | Show what would be added, then add it after you confirm (`--apply` skips the question, `--max N` limits the number, `--playlist "Name"` adds to a playlist for this run). With "just show me" it prints the list with links |
| `./tiktok-to-spotify login` | Log in to Spotify again |
| `./tiktok-to-spotify status` | Show what's done and what comes next |
| `./tiktok-to-spotify check` | Check Python, Playwright and the browser, and name your settings file and data folder |

Options for the first command: `--refetch` looks up every sound again, `--accept-missing` keeps going after three
sounds in a row without data (if they really were deleted), and `--no-browser` doesn't open the page.

## Language

Messages are in English or German. The tool follows your system language unless you pass `--lang en` or `--lang de`
or set the environment variable `TTS_LANG`. The review page follows your browser's language and has a switch at the
top.

## Where your data is kept

The tool keeps everything on your computer, in a folder of its own:

- Windows: `%LOCALAPPDATA%\tiktok-to-spotify`
- macOS: `~/Library/Application Support/tiktok-to-spotify`
- Linux: `$XDG_STATE_HOME/tiktok-to-spotify` or `~/.local/state/tiktok-to-spotify`

In it, the `data` folder holds your saved sounds, the TikTok clips, the covers and your decisions. `settings.env`
holds your Spotify app's Client ID and your choice of where songs go. `spotify_token.json` is your Spotify login. The
login uses PKCE, so there is no client secret to keep safe.

If you run the tool from a folder of this project and it has its own `data` folder or `.env` file from before, the
tool uses those as long as the folder above has none of them. `status` and `check` print which settings file and data
folder are in use, and name the other one when both exist. Git ignores `data` and `.env`, and the Spotify login stays
in the folder above, so none of it can end up in a commit by accident.

The tool connects to tiktok.com and TikTok's media servers (one sound page with its clip and cover at a time),
open.spotify.com (the suggested tracks), and Spotify's login and Web API (your Liked Songs or playlist; with
"just show me" the tool doesn't contact them). The review page loads the
Spotify player only when you click it.

## Tests

```sh
pip install -r requirements-dev.txt
python -m pytest
npm ci
npm test
```

`python -m pytest` runs the tool's tests. `npm ci` and `npm test` (Node.js 18 or newer) run the browser tests of the
review page; the tool itself doesn't need Node.js. The tests run against local fakes of TikTok and Spotify and never
contact the real services.

## License

MIT, see [LICENSE](LICENSE). Parts of the export reader come from SoundCache (MIT); details are in
[THIRD_PARTY.md](THIRD_PARTY.md).

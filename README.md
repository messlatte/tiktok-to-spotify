# tiktok-to-spotify

[Deutsch](README.de.md)

tiktok-to-spotify finds the songs behind the sounds you saved on TikTok and adds them to your Spotify Liked Songs or
a playlist. Searching Spotify for the title and taking the first hit often gives a different recording: a slowed
version when you saved the sped-up one, or a remix instead of the original.

This tool picks a song by itself only when everything points to the same recording: it is an official TikTok sound
(a song from TikTok's music library) that TikTok links to a Spotify track, the titles match including the version,
and at least one artist is the same. For every other sound you listen to the TikTok clip next to the Spotify
suggestion and decide. Nothing goes into your Liked Songs or a playlist until you have seen the list and said yes.

Everything happens on a page in your browser. The page comes from the tool on your own computer, not from a website.

![The start page: where your songs go, your TikTok export, then choosing songs](docs/images/start.png)

<img src="docs/images/review.png" alt="The review page on a computer: the TikTok clip next to the Spotify suggestion, with Skip and Add" width="72%"> <img src="docs/images/review-phone.png" alt="The same review page on a phone" width="24%">

The screenshots use made-up demo data.

## Before you start: the risks

To find out which song a sound is, the tool opens the public page of each sound on tiktok.com in a browser
without a window (a headless browser) and reads what the page loads. TikTok's Terms of Service forbid extracting data from the platform with automated
software that TikTok has not approved (section 4.5 in the EEA version of July 2026; other regions may number it
differently). Using this tool breaks that rule, and TikTok could block your IP address for a while. You use it at
your own risk.

The tool also reads the public Spotify page of each suggested track, one page per second. Spotify's User Guidelines
forbid crawling and scraping Spotify to collect information, so this part breaks a rule too. It reads these pages
without your Spotify login.

The tool doesn't log in to TikTok, doesn't use your cookies, doesn't hide that it is a headless browser and doesn't
solve captchas. If TikTok shows a captcha, the run stops. Continue it a few hours later and it carries on where it
stopped.

This project is not affiliated with TikTok or Spotify.

## What you need

- Your TikTok data export in JSON format. In the TikTok app, go to Profile → ☰ → Settings and privacy → Account →
  Download your data. Choose JSON, request the data and download the file once TikTok has it ready, which can take
  a few hours to a few days.
- Spotify Premium, if the tool should save the songs for you (to your Liked Songs or a playlist). For that you need
  your own Spotify developer app, and Spotify only runs such apps for owners with Premium. One shared app for
  everybody won't work, because an app in Development Mode allows at most five users. The start page walks you
  through creating yours in about five minutes. If you only want a list and save the songs yourself, you need
  neither Premium nor a developer app.
- Python 3.10 or newer. Download it from [python.org/downloads](https://www.python.org/downloads/). On Windows, tick
  "Add python.exe to PATH" in the installer.
- Google Chrome or Microsoft Edge. Most computers have one of them. If you have neither, the tool tells you the one
  command that installs a browser for it.

It runs on Windows, macOS and Linux.

## Install and start

Open a terminal (on Windows "Terminal" or "Command Prompt" from the Start menu, on a Mac "Terminal") and run:

```sh
pip install https://github.com/messlatte/tiktok-to-spotify/archive/refs/heads/main.zip
```

This installs the tool straight from this GitHub page. If your system says `pip` is unknown, type `py -m pip`
instead of `pip` on Windows and `python3 -m pip` on a Mac. On Linux, and on a Mac with Python from Homebrew, pip may
refuse with "externally-managed-environment". There, install pipx (`brew install pipx` on a Mac, your package
manager on Linux) and type `pipx install` and the same address.

Then start the tool:

```sh
tiktok-to-spotify
```

If your terminal doesn't know that command yet, use `py -m tiktok_to_spotify` (Windows) or
`python3 -m tiktok_to_spotify` (Mac and Linux). If you installed with pipx, run `pipx ensurepath` instead,
open a new terminal and type `tiktok-to-spotify` there.

Your browser opens the start page. From here on you need the terminal only to start the tool again. You can close it:
the page keeps working, because the tool runs a small local server in the background. It keeps running until you
stop it or restart your computer, and it does not start again by itself. To stop it, run
`tiktok-to-spotify review --stop`.

If another program already uses port 8765 (the Anki add-on AnkiConnect does, for example), the tool says so. Then
start it with `tiktok-to-spotify --port 8770` and add the same `--port 8770` whenever you start or stop it.

To update later, run the install command again with `--force-reinstall`:

```sh
pip install --force-reinstall https://github.com/messlatte/tiktok-to-spotify/archive/refs/heads/main.zip
```

With pipx, run `pipx reinstall tiktok-to-spotify` instead.

To remove the tool, stop it with `tiktok-to-spotify review --stop`, then run `pip uninstall tiktok-to-spotify`
(with pipx: `pipx uninstall tiktok-to-spotify`). pip leaves Playwright installed; remove it with
`pip uninstall playwright` if nothing else needs it. Your data and your Spotify login stay in the folder listed
under "Where your data is kept"; delete it if you want. To take back the tool's access to your Spotify account,
open [spotify.com/account/apps](https://www.spotify.com/account/apps/) and remove the app with the name you gave it
during setup.

### Start by double-click instead

You can also download this project from GitHub (green "Code" button, then "Download ZIP"), unpack it and
double-click `Start.cmd` (Windows) or `Start.command` (Mac) instead of installing the tool with pip. Both are short text files that you can open in an editor
and read. You still need Python, and once Playwright, the part the tool uses to open TikTok pages in a browser: run
`pip install playwright` in a terminal (on a Mac `python3 -m pip install playwright`). The page tells you if it is
missing.

The first time, your system may ask before running them, because they come from the internet and aren't signed. On
Windows, an "Open File - Security Warning" window may appear. Click "Run". On a Mac, open System Settings → Privacy & Security after the first try and click "Open Anyway". If Windows refuses to
run the file at all (Smart App Control does that), use the terminal instead.

## Use

The start page takes you through three steps and then adds your songs. It always shows what comes next as a
button.

### 1. Where songs go

- Your Liked Songs (the default).
- A playlist. Type a name. If one of your playlists already has it, the songs go there; otherwise the tool creates a
  new one.
- Just show me. The tool writes nothing to Spotify and you don't need a developer app. At the end you get the list
  with a link to each song. On the review page, click "Play Spotify preview" and then "Save on Spotify" (⊕) in
  Spotify's player. If you aren't logged in to Spotify in that browser, the button opens the song on Spotify, where
  you save it.

For Liked Songs or a playlist, the page then helps you set up your Spotify app: it links to the developer dashboard,
shows the redirect address with a copy button, checks the Client ID you paste and logs you in. Spotify's login
opens in a new tab, on Spotify's own page.

### 2. Your TikTok export

Drop the .zip or .json file on the page (up to 100 MB). The tool reads it and looks up each sound on TikTok. It waits
four to eight seconds between sounds, so a thousand saved sounds take a few hours. The page shows how far it is. You
can close the tab, the run goes on.

If TikTok asks for a captcha, the run stops and the page says so. Wait a few hours, then click "Continue the run".
It skips what it already has.

### 3. Choose songs

Exact matches go in unless you press "Leave out" under "Exact matches". You see the other sounds one at a time,
sorted into groups with the likely matches first. Play the TikTok clip, click "Play Spotify preview" next to it, then
choose Add or Skip (keys A and S; Z undoes the last choice). If you know the right song, paste its Spotify link under
"Other song…". Each choice is saved right away, so you can close the page and come back later.

### Add the songs

Back on the start page, "Add your songs" shows the list first: the songs, how many there are and where they go.
The tool writes nothing to Spotify until you click the button below it ("Add 12 songs", with your number). Songs that are already there are not added again, and neither are songs an
earlier run added that you have removed since.

With Liked Songs, read the list carefully before you click. The tool can't remove the songs again for you, and the
new ones mix with the songs already in your Liked Songs. To keep them apart, choose a playlist.

The playlist is called "TikTok favorites" unless you named it. The tool keeps adding to the playlist it used last,
even if you renamed it in Spotify. It asks Spotify to keep a new playlist off your profile. Apps can't create a fully
private playlist, though: anyone with the link can open it. To change that, open the playlist in Spotify and choose
"Make private". If Spotify shows it on your profile anyway, the tool tells you.

## Is it safe?

- The tool itself is Python code that anyone can read, and `Start.cmd` and `Start.command` are four lines of text
  each. pip also installs Playwright, an open-source library that Microsoft maintains. The tool uses it to open
  TikTok pages in a browser without a window.
- The tool runs only on your computer. The page lives at `http://127.0.0.1:8765` (or the port you chose), an address
  only your own computer can reach. Each time the tool's server starts, it creates a new secret that the page has to send with every change,
  so another website you have open can't change anything.
- It never sees your Spotify password. You log in on Spotify's own page (the tool needs no secret key for
  this). Depending on where the songs go, Spotify gives the tool access to your library (Liked Songs; this also
  covers saved albums and podcasts) or to your playlists (the private ones too), and nothing else.
- It talks only to TikTok and Spotify (see "Where your data is kept").

## In the terminal

Every step also works as a command. After `pip install` the command is `tiktok-to-spotify`. In a project folder you
downloaded, use `.\tiktok-to-spotify.cmd` on Windows and `./tiktok-to-spotify` on macOS and Linux.

| Command | What it does |
|---|---|
| `tiktok-to-spotify` | Open the start page (starts the local server if it isn't running; `--port N` uses another port) |
| `tiktok-to-spotify <export>` | Read the export, look up every sound, sort them and open the review page |
| `tiktok-to-spotify review` | Open the review page again (`--stop` ends the local server) |
| `tiktok-to-spotify setup` | Choose where songs go and set up your own Spotify app, step by step |
| `tiktok-to-spotify add` | Show what would be added, then add it after you confirm (`--apply` skips the question, `--max N` limits the number, `--playlist "Name"` adds to a playlist for this run). With "just show me" it prints the list with links |
| `tiktok-to-spotify login` | Log in to Spotify again |
| `tiktok-to-spotify status` | Show what's done and what comes next |
| `tiktok-to-spotify check` | Check Python, Playwright and the browser, and name your settings file and data folder |

You can pass the export as the .zip, the unpacked folder or the JSON file. Options for that command: `--refetch`
looks up every sound again, `--accept-missing` keeps going after three sounds in a row without data (if they really
were deleted), and `--no-browser` doesn't open the page. You can stop a run with Ctrl+C; the next one skips what it
already has.

## Language

Messages are in English or German. The tool follows your system language unless you pass `--lang en` or `--lang de`
or set the environment variable `TTS_LANG`. The pages follow your browser's language and have a switch.

## Where your data is kept

The tool keeps everything on your computer, in a folder of its own:

- Windows: `%LOCALAPPDATA%\tiktok-to-spotify`
- macOS: `~/Library/Application Support/tiktok-to-spotify`
- Linux: `$XDG_STATE_HOME/tiktok-to-spotify` or `~/.local/state/tiktok-to-spotify`

In it, the `data` folder holds your saved sounds, the TikTok clips, the covers and your decisions. An export you
upload on the start page is kept there as one file in `upload`; the newest one is used. `settings.env` holds your
Spotify app's Client ID and your choice of where songs go (`SAVE_TO`: `liked`, `playlist` or `show`).
`spotify_token.json` is your Spotify login.

If you run the tool from a downloaded copy of this project, it uses the copy's `data` folder when the user folder
listed above has no `data` folder, and the copy's `.env` file when the user folder has no `settings.env`. `status` and `check` print which settings file and
data folder are in use, and name the other one when both exist. Git ignores `data` and `.env`, and the Spotify login
is kept in the user folder, so none of it can end up in a commit by accident.

The tool connects to tiktok.com and TikTok's media servers (one sound page with its clip and cover at a time),
open.spotify.com (the suggested tracks), and Spotify's login and Web API (your Liked Songs or playlist; with
"just show me" the tool doesn't contact them). The review page loads the Spotify player only when you click it.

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

## Contributing

Pull requests are welcome. I won't merge stealth plugins, captcha solvers or anything else that hides the tool from
TikTok or Spotify.

## License

MIT, see [LICENSE](LICENSE). Parts of the export reader come from SoundCache (MIT); details are in
[THIRD_PARTY.md](THIRD_PARTY.md).

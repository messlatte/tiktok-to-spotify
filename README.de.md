# tiktok-to-spotify

[English](README.md)

tiktok-to-spotify findet die Songs hinter den Sounds, die du auf TikTok gespeichert hast, und fügt sie zu deinen
Spotify-Lieblingssongs oder einer Playlist hinzu. Sucht man nur den Titel auf Spotify und nimmt den ersten Treffer,
bekommt man oft eine andere Aufnahme: die langsame Version, obwohl du die schnelle gespeichert hast, oder einen Remix
statt des Originals.

Dieses Tool wählt einen Song nur dann von selbst aus, wenn alles auf dieselbe Aufnahme hindeutet: Es ist ein offizieller
TikTok-Sound (ein Song aus TikToks Musikbibliothek), den TikTok mit einem Spotify-Song verknüpft, die Titel stimmen
samt Version überein, und mindestens ein Künstler ist derselbe. Bei allen anderen Sounds hörst du den
TikTok-Ausschnitt neben dem Spotify-Vorschlag und entscheidest selbst. In deine Lieblingssongs oder eine Playlist kommt
erst etwas, wenn du die Liste gesehen und zugestimmt hast.

Alles läuft auf einer Seite in deinem Browser. Die Seite kommt vom Tool auf deinem eigenen Rechner, nicht von einer
Website.

![Die Startseite: wohin die Songs kommen, dein TikTok-Export, dann die Auswahl](docs/images/start.png)

<img src="docs/images/review.png" alt="Die Auswahlseite am Computer: der TikTok-Clip neben dem Vorschlag von Spotify, mit Überspringen und Hinzufügen" width="72%"> <img src="docs/images/review-phone.png" alt="Dieselbe Auswahlseite am Handy" width="24%">

Die Screenshots zeigen die englische Oberfläche mit erfundenen Beispieldaten. Die Seite gibt es auch auf Deutsch.

## Vorher wissen: die Risiken

Um herauszufinden, welcher Song hinter einem Sound steckt, öffnet das Tool die öffentliche Seite jedes Sounds auf
tiktok.com in einem Browser ohne Fenster und liest, was die Seite lädt. TikToks Nutzungsbedingungen verbieten, mit
automatisierter Software, die TikTok nicht freigegeben hat, Daten von der Plattform zu holen (Abschnitt 4.5 in der
EWR-Fassung vom Juli 2026; in anderen Regionen kann die Nummer anders sein). Wenn du das Tool benutzt, verstößt du
gegen diese Regel, und TikTok könnte deine IP-Adresse eine Zeit lang sperren. Das Risiko trägst du selbst.

Das Tool liest außerdem die öffentliche Spotify-Seite jedes vorgeschlagenen Songs, eine Seite pro Sekunde. Spotifys
Nutzerrichtlinien verbieten Crawling und Scraping, also das automatische Sammeln von Informationen. Damit verstößt
auch dieser Teil gegen eine Regel. Diese Seiten liest es ohne deine Spotify-Anmeldung.

Das Tool meldet sich nicht bei TikTok an, benutzt keine Cookies von dir, verbirgt nicht, dass es ein Browser ohne
Fenster ist, und löst keine Captchas. Zeigt TikTok ein Captcha, hält der Lauf an. Setz ihn ein paar Stunden später
fort, dann macht er dort weiter, wo er aufgehört hat.

Das Projekt gehört weder zu TikTok noch zu Spotify.

## Was du brauchst

- Deinen TikTok-Datenexport im JSON-Format. In der TikTok-App gehst du auf Profil → ☰ → Einstellungen und
  Datenschutz → Konto → Deine Daten herunterladen. Wähl JSON, fordere die Daten an und lade die Datei herunter,
  sobald TikTok sie bereitgestellt hat. Das kann ein paar Stunden bis Tage dauern.
- Spotify Premium, wenn das Tool die Songs für dich speichern soll (in deinen Lieblingssongs oder einer Playlist).
  Dafür brauchst du eine eigene Spotify-Entwickler-App, und Spotify lässt solche Apps nur für Besitzer mit Premium
  laufen. Eine gemeinsame App für alle geht nicht, weil eine App im Development Mode höchstens fünf Nutzer haben
  darf. Die Startseite führt dich durch das Anlegen deiner App, das dauert etwa fünf Minuten. Willst du nur eine
  Liste und speicherst die Songs selbst, brauchst du weder Premium noch eine Entwickler-App.
- Python 3.10 oder neuer. Lade es von [python.org/downloads](https://www.python.org/downloads/) herunter. Unter
  Windows setzt du im Installationsprogramm den Haken bei „Add python.exe to PATH“.
- Google Chrome oder Microsoft Edge. Die meisten Rechner haben einen von beiden. Hast du keinen, nennt dir das Tool
  den einen Befehl, der einen Browser dafür installiert.

Es läuft unter Windows, macOS und Linux.

## Installieren und starten

Öffne ein Terminal (unter Windows „Terminal“ oder „Eingabeaufforderung“ aus dem Startmenü, am Mac „Terminal“) und
gib ein:

```sh
pip install https://github.com/messlatte/tiktok-to-spotify/archive/refs/heads/main.zip
```

Damit installierst du das Tool direkt von dieser GitHub-Seite. Sagt dein System, `pip` sei unbekannt, schreib unter
Windows `py -m pip` statt `pip` und am Mac `python3 -m pip`. Unter Linux und am Mac mit Python aus Homebrew bricht
pip vielleicht mit „externally-managed-environment“ ab. Installier dort pipx (am Mac `brew install pipx`, unter
Linux über deine Paketverwaltung) und gib `pipx install` und dieselbe Adresse ein.

Dann startest du das Tool:

```sh
tiktok-to-spotify
```

Kennt dein Terminal den Befehl noch nicht, nimm `py -m tiktok_to_spotify` (Windows) oder
`python3 -m tiktok_to_spotify` (Mac und Linux). Hast du mit pipx installiert, führ stattdessen `pipx ensurepath`
aus, öffne ein neues Terminal und gib dort `tiktok-to-spotify` ein.

Dein Browser öffnet die Startseite. Ab hier brauchst du das Terminal nur, um das Tool wieder zu starten. Du kannst es
schließen: Die Seite läuft weiter, weil das Tool im Hintergrund einen kleinen Server auf deinem Rechner betreibt. Er
läuft, bis du ihn beendest oder den Rechner neu startest, und startet nicht von selbst wieder. Beenden kannst du ihn
mit `tiktok-to-spotify review --stop`.

Belegt schon ein anderes Programm den Port 8765 (das Anki-Add-on AnkiConnect zum Beispiel), sagt dir das Tool das.
Starte es dann mit `tiktok-to-spotify --port 8770` und häng dasselbe `--port 8770` an, wann immer du es startest
oder beendest.

Zum Aktualisieren gibst du den Installationsbefehl noch einmal mit `--force-reinstall` ein:

```sh
pip install --force-reinstall https://github.com/messlatte/tiktok-to-spotify/archive/refs/heads/main.zip
```

Mit pipx nimmst du stattdessen `pipx reinstall tiktok-to-spotify`.

Zum Entfernen beendest du das Tool mit `tiktok-to-spotify review --stop` und gibst dann
`pip uninstall tiktok-to-spotify` ein (mit pipx: `pipx uninstall tiktok-to-spotify`). Playwright lässt pip dabei
stehen; entfernen kannst du es mit `pip uninstall playwright`, wenn nichts anderes es braucht. Deine Daten und deine
Spotify-Anmeldung bleiben in dem Ordner, der unter „Wo deine Daten liegen“ steht; lösch ihn, wenn du willst. Den
Zugriff des Tools auf dein Spotify-Konto nimmst du unter
[spotify.com/account/apps](https://www.spotify.com/account/apps/) zurück. Dort steht es unter dem Namen, den du
deiner Spotify-App beim Einrichten gegeben hast.

### Stattdessen per Doppelklick starten

Du kannst das Projekt auch von GitHub herunterladen (grüner Knopf „Code“, dann „Download ZIP“), entpacken und
`Start.cmd` (Windows) oder `Start.command` (Mac) doppelklicken, statt das Tool mit pip zu installieren. Beides sind kurze Textdateien, die du in einem Editor
öffnen und lesen kannst. Python brauchst du trotzdem, und einmal Playwright, einen Baustein, mit dem das Tool die
TikTok-Seiten im Browser öffnet: Gib dafür im Terminal `pip install playwright` ein (am Mac
`python3 -m pip install playwright`). Die Seite sagt dir, wenn es fehlt.

Beim ersten Start fragt dein System vielleicht nach, weil die Dateien aus dem Internet kommen und nicht signiert sind. Unter
Windows erscheint vielleicht das Fenster „Datei öffnen - Sicherheitswarnung“. Klick dort auf „Ausführen“. Am Mac öffnest du nach dem ersten Versuch Systemeinstellungen →
Datenschutz & Sicherheit und klickst auf „Dennoch öffnen“. Lässt Windows die Datei gar nicht laufen (das macht die
Intelligente App-Steuerung), nimm das Terminal.

## Benutzen

Die Startseite führt dich durch drei Schritte und fügt danach deine Songs hinzu. Was als Nächstes kommt, zeigt sie
immer als Knopf.

### 1. Wohin die Songs kommen

- In deine Lieblingssongs (Standard).
- In eine Playlist. Gib einen Namen ein. Heißt eine deiner Playlists schon so, kommen die Songs dort hinein, sonst
  legt das Tool eine neue an.
- Nur anzeigen. Das Tool schreibt nichts in Spotify, und du brauchst keine Entwickler-App. Am Ende bekommst du die
  Liste mit einem Link zu jedem Song. Klick auf der Auswahlseite auf „Spotify-Vorschau abspielen“ und dann auf
  „Save on Spotify“ (⊕) im Spotify-Player. Bist du in diesem Browser nicht bei Spotify angemeldet, öffnet der Knopf
  den Song auf Spotify, und du speicherst ihn dort.

Bei Lieblingssongs oder einer Playlist hilft dir die Seite danach, deine Spotify-App einzurichten: Sie verlinkt das
Entwickler-Dashboard, zeigt die Redirect-Adresse mit einem Kopieren-Knopf, prüft die Client-ID, die du einfügst, und
meldet dich an. Die Spotify-Anmeldung öffnet sich in einem neuen Tab, auf Spotifys eigener Seite.

### 2. Dein TikTok-Export

Leg die .zip- oder .json-Datei auf der Seite ab (bis 100 MB). Das Tool liest sie und schlägt jeden Sound auf TikTok
nach. Zwischen zwei Sounds wartet es vier bis acht Sekunden, bei tausend gespeicherten Sounds dauert es also ein paar
Stunden. Die Seite zeigt dir, wie weit es ist. Du kannst den Tab schließen, der Lauf geht weiter.

Fragt TikTok nach einem Captcha, hält der Lauf an, und die Seite sagt dir das. Warte ein paar Stunden und klick dann
auf „Lauf fortsetzen“. Was schon da ist, überspringt er.

### 3. Songs auswählen

Die exakten Treffer werden hinzugefügt, solange du unter „Exakte Treffer“ nicht auf „Weglassen“ klickst. Die übrigen
Sounds siehst du einzeln nacheinander, nach Gruppen sortiert und die wahrscheinlichen Treffer zuerst. Spiel den
TikTok-Ausschnitt ab, klick daneben auf „Spotify-Vorschau abspielen“ und wähl dann Hinzufügen oder Überspringen
(Tasten A und S, Z nimmt die letzte Entscheidung zurück). Kennst du den richtigen Song, füg seinen Spotify-Link unter
„Anderer Song …“ ein. Jede Entscheidung wird sofort gespeichert. Du kannst die Seite also schließen und später
weitermachen.

### Die Songs hinzufügen

Zurück auf der Startseite zeigt dir „Songs hinzufügen“ zuerst die Liste: die Songs, wie viele es sind und wohin sie
kommen. Das Tool schreibt erst in Spotify, wenn du auf den Knopf darunter klickst („12 Songs hinzufügen“, mit deiner Zahl). Songs,
die schon dort sind, kommen nicht noch einmal hinein. Das gilt auch für Songs, die ein früherer Lauf hinzugefügt hat
und die du seitdem entfernt hast.

Bei den Lieblingssongs schau dir die Liste genau an, bevor du klickst. Das Tool kann die Songs dort nicht wieder für
dich entfernen, und die neuen mischen sich mit denen, die schon drin sind. Willst du sie getrennt halten, nimm eine
Playlist.

Die Playlist heißt „TikTok Favoriten“, außer du hast einen anderen Namen gewählt. Das Tool fügt weiter zu der
Playlist hinzu, die es zuletzt benutzt hat, auch wenn du sie in Spotify umbenannt hast. Es bittet Spotify, eine neue
Playlist nicht in deinem Profil zu zeigen. Ganz privat können Apps eine Playlist aber nicht anlegen: Wer den Link hat,
kann sie öffnen. Willst du das ändern, öffne die Playlist in Spotify und wähl „Auf privat umstellen“. Zeigt Spotify
sie trotzdem in deinem Profil, sagt dir das Tool Bescheid.

## Ist das sicher?

- Das Tool selbst ist Python-Code, den jeder lesen kann, und `Start.cmd` und `Start.command` sind je vier Zeilen
  Text. pip installiert außerdem Playwright, eine quelloffene Bibliothek, die Microsoft pflegt. Damit öffnet das
  Tool die TikTok-Seiten in einem Browser ohne Fenster.
- Das Tool läuft nur auf deinem Rechner. Die Seite liegt unter `http://127.0.0.1:8765` (oder dem Port, den du
  gewählt hast), einer Adresse, die nur dein eigener Rechner erreicht. Bei jedem Start des Servers entsteht ein neuer Geheimwert, den die Seite bei jeder
  Änderung mitschicken muss. Eine andere Website, die du offen hast, kann deshalb nichts ändern.
- Dein Spotify-Passwort sieht es nie. Du meldest dich auf Spotifys eigener Seite an (einen geheimen Schlüssel braucht das
  Tool dafür nicht). Je nachdem, wohin die Songs kommen, gibt Spotify dem Tool Zugriff auf deine Bibliothek
  (Lieblingssongs; das umfasst auch gespeicherte Alben und Podcasts) oder auf deine Playlists (auch die privaten),
  sonst auf nichts.
- Es spricht nur mit TikTok und Spotify (siehe „Wo deine Daten liegen“).

## Im Terminal

Jeder Schritt geht auch als Befehl. Nach `pip install` heißt der Befehl `tiktok-to-spotify`. In einem
heruntergeladenen Projektordner schreibst du unter Windows `.\tiktok-to-spotify.cmd` und unter macOS und Linux
`./tiktok-to-spotify`.

| Befehl | Was er macht |
|---|---|
| `tiktok-to-spotify` | Die Startseite öffnen (startet den Server auf deinem Rechner, falls er nicht läuft; `--port N` nimmt einen anderen Port) |
| `tiktok-to-spotify <export>` | Export einlesen, jeden Sound nachschlagen, einordnen und die Auswahlseite öffnen |
| `tiktok-to-spotify review` | Die Auswahlseite wieder öffnen (`--stop` beendet den Server) |
| `tiktok-to-spotify setup` | Wählen, wohin die Songs kommen, und deine eigene Spotify-App Schritt für Schritt einrichten |
| `tiktok-to-spotify add` | Zeigen, was hinzugefügt würde, und es nach deiner Zustimmung hinzufügen (`--apply` fragt nicht nach, `--max N` begrenzt die Anzahl, `--playlist "Name"` fügt für diesen Lauf zu einer Playlist hinzu). Bei „Nur anzeigen“ gibt es die Liste mit Links aus |
| `tiktok-to-spotify login` | Neu bei Spotify anmelden |
| `tiktok-to-spotify status` | Zeigen, was erledigt ist und was als Nächstes kommt |
| `tiktok-to-spotify check` | Python, Playwright und den Browser prüfen und zeigen, welche Einstellungsdatei und welcher Datenordner gelten |

Den Export kannst du als .zip-Datei, als entpackten Ordner oder als JSON-Datei angeben. Optionen für diesen Befehl:
`--refetch` schlägt jeden Sound neu nach, `--accept-missing` läuft auch nach drei Sounds ohne Daten in Folge weiter
(wenn sie wirklich gelöscht sind), und `--no-browser` öffnet die Seite nicht. Mit Strg+C brichst du einen Lauf ab, der
nächste überspringt, was schon da ist.

## Sprache

Die Meldungen gibt es auf Englisch und Deutsch. Das Tool richtet sich nach der Sprache deines Systems, außer du gibst
`--lang en` oder `--lang de` an oder setzt die Umgebungsvariable `TTS_LANG`. Die Seiten richten sich nach der Sprache
deines Browsers und haben einen Umschalter.

## Wo deine Daten liegen

Das Tool speichert alles auf deinem Rechner, in einem eigenen Ordner:

- Windows: `%LOCALAPPDATA%\tiktok-to-spotify`
- macOS: `~/Library/Application Support/tiktok-to-spotify`
- Linux: `$XDG_STATE_HOME/tiktok-to-spotify` oder `~/.local/state/tiktok-to-spotify`

Darin liegt der Ordner `data` mit deinen gespeicherten Sounds, den TikTok-Ausschnitten, den Covern und deinen
Entscheidungen. Einen Export, den du auf der Startseite hochlädst, legt das Tool dort als eine Datei in `upload` ab;
benutzt wird der neueste. In `settings.env` stehen die Client-ID deiner Spotify-App und deine Wahl, wohin die Songs
kommen (`SAVE_TO`: `liked`, `playlist` oder `show`). `spotify_token.json` ist deine Spotify-Anmeldung.

Startest du das Tool aus einer heruntergeladenen Kopie des Projekts, nutzt es deren Ordner `data`, wenn der oben
genannte Ordner keinen Ordner `data` hat, und deren `.env`-Datei, wenn dort keine `settings.env` liegt. `status` und `check` zeigen,
welche Einstellungsdatei und welcher Datenordner gelten, und nennen die andere, wenn es beide gibt. Git ignoriert
`data` und `.env`, und die Spotify-Anmeldung liegt im oben genannten Ordner. So landet nichts davon aus Versehen in
einem Commit.

Das Tool verbindet sich mit tiktok.com und den Medienservern von TikTok (immer eine Sound-Seite mit Ausschnitt und
Cover nach der anderen), mit open.spotify.com (die vorgeschlagenen Songs) und mit der Anmeldung und der Web API von
Spotify (deine Lieblingssongs oder Playlist, bei „Nur anzeigen“ entfällt das). Die Auswahlseite lädt den
Spotify-Player erst, wenn du darauf klickst.

## Tests

```sh
pip install -r requirements-dev.txt
python -m pytest
npm ci
npm test
```

`python -m pytest` startet die Tests des Tools. `npm ci` und `npm test` (Node.js 18 oder neuer) starten die
Browser-Tests der Auswahlseite; das Tool selbst braucht kein Node.js. Die Tests laufen gegen nachgebaute Server von
TikTok und Spotify auf deinem Rechner und rufen die echten Dienste nie auf.

## Mitmachen

Pull Requests sind willkommen. Stealth-Plugins, Captcha-Löser und alles andere, was das Tool vor TikTok oder Spotify
versteckt, nehme ich nicht an.

## Lizenz

MIT, siehe [LICENSE](LICENSE). Teile des Export-Lesers stammen aus SoundCache (MIT), Einzelheiten stehen in
[THIRD_PARTY.md](THIRD_PARTY.md).

# tiktok-to-spotify

[English](README.md)

Du hast auf TikTok Hunderte Sounds gespeichert und willst die Songs dahinter auf Spotify haben. Die
meisten Tools suchen dafür den Titel auf Spotify und nehmen den ersten Treffer. So landet oft die langsame Version in
der Playlist, obwohl du die schnelle gespeichert hast, oder ein Remix des Originals.

Dieses Tool fügt einen Song nur dann selbst hinzu, wenn alles auf dieselbe Aufnahme hindeutet: Es ist ein offizieller
TikTok-Sound (ein Song aus TikToks Musikbibliothek), den TikTok mit einem Spotify-Song verknüpft, die Titel stimmen
samt Version überein, und mindestens ein Künstler ist derselbe. Über alle anderen Sounds entscheidest du auf einer Seite, die auf deinem Rechner läuft. Dort
hörst du den TikTok-Ausschnitt neben dem Spotify-Vorschlag. In deine Lieblingssongs oder eine Playlist kommt erst
etwas, wenn du die Liste gesehen und zugestimmt hast.

## Vorher wissen: die Risiken

Um herauszufinden, welcher Song hinter einem Sound steckt, öffnet das Tool die öffentliche Seite jedes Sounds auf
tiktok.com in einem Browser ohne Fenster und liest, was die Seite lädt. TikToks Nutzungsbedingungen verbieten, Daten
mit automatisierter Software von der Plattform zu holen, die TikTok nicht freigegeben hat (Abschnitt 4.5 in der
EWR-Fassung vom Juli 2026; in anderen Regionen kann die Nummer anders sein). Wenn du das Tool benutzt, verstößt du
gegen diese Regel, und TikTok könnte deine IP-Adresse eine Zeit lang sperren. Das Risiko trägst du selbst.

Das Tool liest außerdem die öffentliche Spotify-Seite jedes vorgeschlagenen Songs, eine Seite pro Sekunde. Spotifys
Nutzerrichtlinien verbieten Crawling und Scraping, also das automatische Sammeln von Informationen. Damit verstößt
auch dieser Teil gegen eine Regel.

Das Tool meldet sich nicht bei TikTok an, benutzt keine Cookies von dir, verbirgt nicht, dass es ein Browser ohne
Fenster ist, und löst keine Captchas. Zeigt TikTok ein Captcha, hält der Lauf an. Starte ihn ein paar Stunden später
noch mal, dann macht er dort weiter. Bitte bau keine Stealth-Plugins oder Captcha-Löser ein.

Das Projekt gehört weder zu TikTok noch zu Spotify.

## Was du brauchst

- Deinen TikTok-Datenexport im JSON-Format. In der TikTok-App gehst du auf Profil → ☰ → Einstellungen und
  Datenschutz → Konto → Deine Daten herunterladen. Wähl JSON, fordere die Daten an und lade die Datei herunter,
  sobald TikTok sie bereitgestellt hat. Das dauert ein paar Stunden bis Tage.
- Spotify Premium, wenn das Tool die Songs für dich speichern soll (in deinen Lieblingssongs oder einer Playlist).
  Dafür brauchst du eine eigene Spotify-Entwickler-App, und Spotify lässt solche Apps nur für Besitzer mit Premium
  laufen. Eine gemeinsame App für alle geht nicht, weil eine App im Development Mode höchstens fünf Nutzer haben
  darf. Die Einrichtung führt dich durch das Anlegen deiner App, das dauert etwa fünf Minuten. Willst du nur eine
  Liste und speicherst die Songs selbst, brauchst du weder Premium noch eine Entwickler-App.
- Python 3.10 oder neuer. Lade es von [python.org/downloads](https://www.python.org/downloads/) herunter. Unter
  Windows setzt du im Installationsprogramm den Haken bei „Add python.exe to PATH“.
- Google Chrome oder Microsoft Edge. Die meisten Rechner haben einen von beiden. Hast du keinen, installiert ein
  einzelner Befehl einen Browser für das Tool (siehe Installieren).

Es läuft unter Windows, macOS und Linux.

## Installieren

Öffne ein Terminal (unter Windows „Terminal“ oder „Eingabeaufforderung“ aus dem Startmenü, am Mac „Terminal“) und
gib diese eine Zeile ein:

```sh
pip install tiktok-to-spotify
```

Danach startest du das Tool mit `tiktok-to-spotify <dein-export.zip>`. Sagt dein System, `pip` sei unbekannt, nimm
`python -m pip install tiktok-to-spotify` (unter Windows `py -m pip install tiktok-to-spotify`).

`tiktok-to-spotify check` zeigt dir, ob Python, Playwright und ein Browser da sind. Findet es keinen Browser, führ
einmal den Befehl aus, den es ausgibt. Er lautet `python -m playwright install chromium`, mit dem Pfad des Python, das
das Tool startet.

Später aktualisierst du mit `pip install --upgrade tiktok-to-spotify` und entfernst das Tool mit
`pip uninstall tiktok-to-spotify`.

In den Beispielen unten steht `./tiktok-to-spotify`. Nach `pip install` gibst du stattdessen `tiktok-to-spotify` ein.
Arbeitest du aus einem Projektordner (siehe unten) unter Windows, schreibst du `.\tiktok-to-spotify.cmd`.

### Aus dem Quellcode

Klone das Projekt oder lade die ZIP-Datei von GitHub herunter und entpacke sie. Installiere es dann aus seinem
Ordner:

```sh
git clone https://github.com/messlatte/tiktok-to-spotify.git
cd tiktok-to-spotify
pip install -e .
```

Eine vorhandene `.env`-Datei und ein vorhandener Ordner `data` im Projektordner werden weiter benutzt.

## Benutzen

### 1. Export einlesen und jeden Sound nachschlagen

```sh
./tiktok-to-spotify ~/Downloads/user_data_tiktok.zip
```

Du kannst die .zip-Datei, den entpackten Ordner oder die JSON-Datei angeben. Zwischen zwei Sounds wartet das Tool
vier bis acht Sekunden, bei tausend gespeicherten Sounds dauert es also ein paar Stunden. Du kannst jederzeit mit
Strg+C abbrechen, der nächste Lauf überspringt, was schon da ist. Am Ende öffnet sich die Auswahlseite in deinem
Browser.

### 2. Auf der Auswahlseite entscheiden

Die Seite läuft nur auf deinem Rechner (`http://127.0.0.1:8765`). Die exakten Treffer werden hinzugefügt, solange
du unter „Exakte Treffer“ nicht auf „Weglassen“ klickst. Die übrigen Sounds siehst du einzeln nacheinander, nach
Gruppen sortiert und die wahrscheinlichen Treffer zuerst. Spiel den TikTok-Ausschnitt ab, klick daneben auf
„Spotify-Vorschau abspielen“ und wähl dann Hinzufügen oder Überspringen (Tasten A und S, Z nimmt die letzte
Entscheidung zurück). Kennst du den richtigen Song, füg seinen Spotify-Link unter „Anderer Song …“ ein. Jede Entscheidung wird sofort gespeichert. Du kannst die Seite also schließen und später mit
`./tiktok-to-spotify review` weitermachen. Du kannst auch „Open review page.cmd“ (Windows) oder
„Open review page.command“ (macOS) doppelklicken.

### 3. Wählen, wohin die Songs kommen, und deine Spotify-App einrichten (einmal)

```sh
./tiktok-to-spotify setup
```

Die Einrichtung fragt zuerst, wohin die passenden Songs sollen:

1. In deine Lieblingssongs (Standard).
2. In eine Playlist. Gib einen neuen Namen ein, dann legt das Tool sie an, oder den Namen einer deiner Playlists,
   dann kommen die Songs dort hinein.
3. Nur anzeigen. Das Tool schreibt nichts in Spotify. Klick auf der Auswahlseite auf „Spotify-Vorschau abspielen“
   und dann auf „Save on Spotify“ (⊕) im Spotify-Player. Bist du in diesem Browser nicht bei Spotify angemeldet,
   öffnet der Knopf den Song auf Spotify, und du speicherst ihn dort. `add` gibt dir die Liste mit Links aus.

Für 1 und 2 braucht der Besitzer der App Spotify Premium, und du brauchst eine eigene Entwickler-App (höchstens fünf
Nutzer pro App). Für 3 brauchst du weder Premium noch eine Entwickler-App, und die Einrichtung ist sofort fertig.
Bei 1 und 2 zeigt dir das Tool die Liste und fragt, bevor es etwas speichert. `add --apply` überspringt die Frage.

Bei 1 und 2 folgen fünf Schritte: Premium, das Entwickler-Dashboard, das Anlegen der App mit der genauen
Redirect-Adresse, das Einfügen der Client-ID (das Tool prüft, ob sie die richtige Form hat) und eine Test-Anmeldung,
die die ganze Einrichtung prüft. Deine Wahl steht danach als `SAVE_TO` in deiner Einstellungsdatei (`liked`, `playlist` oder `show`).
Willst du sie ändern, führ `setup` noch mal aus. Die Test-Anmeldung holt dann die Rechte, die deine neue Wahl braucht
(Lieblingssongs und Playlists brauchen verschiedene).

### 4. Die Songs hinzufügen

```sh
./tiktok-to-spotify add
```

Zuerst zeigt dir ein Probelauf, welche Songs hinzukämen. Geschrieben wird erst, wenn du mit Ja antwortest
(`--apply` überspringt die Frage). Songs,
die schon dort sind, kommen nicht noch einmal hinein. Das gilt auch für Songs, die ein früherer Lauf hinzugefügt hat
und die du seitdem entfernt hast.

Bei den Lieblingssongs schau dir die Liste genau an, bevor du Ja sagst. Das Tool kann die Songs dort nicht wieder
für dich entfernen, und die neuen mischen sich mit denen, die schon drin sind. Willst du sie getrennt halten, nimm
eine Playlist.

Die Playlist heißt „TikTok Favoriten“, außer du hast beim Einrichten einen anderen Namen gewählt. Mit
`--playlist "Name"` fügst du für einen Lauf zu einer anderen Playlist hinzu, auch wenn du Lieblingssongs gewählt
hast. Ohne `--playlist` fügt das Tool weiter zu der Playlist hinzu, die es zuletzt benutzt hat, auch wenn du sie in
Spotify umbenannt hast.

Das Tool bittet Spotify, die neue Playlist nicht in deinem Profil zu zeigen. Ganz privat können Apps eine Playlist
aber nicht anlegen: Wer den Link hat, kann sie öffnen. Willst du das ändern, öffne die Playlist in Spotify und wähl
„Auf privat umstellen“. Zeigt Spotify sie trotzdem in deinem Profil, sagt dir das Tool Bescheid.

## Befehle

| Befehl | Was er macht |
|---|---|
| `./tiktok-to-spotify <export>` | Export einlesen, jeden Sound nachschlagen, einordnen und die Auswahlseite öffnen |
| `./tiktok-to-spotify review` | Die Auswahlseite wieder öffnen (`--stop` beendet ihren Hintergrund-Server) |
| `./tiktok-to-spotify setup` | Wählen, wohin die Songs kommen, und deine eigene Spotify-App Schritt für Schritt einrichten |
| `./tiktok-to-spotify add` | Zeigen, was hinzugefügt würde, und es nach deiner Zustimmung hinzufügen (`--apply` fragt nicht nach, `--max N` begrenzt die Anzahl, `--playlist "Name"` fügt für diesen Lauf zu einer Playlist hinzu). Bei „Nur anzeigen“ gibt es die Liste mit Links aus |
| `./tiktok-to-spotify login` | Neu bei Spotify anmelden |
| `./tiktok-to-spotify status` | Zeigen, was erledigt ist und was als Nächstes kommt |
| `./tiktok-to-spotify check` | Python, Playwright und den Browser prüfen und zeigen, welche Einstellungsdatei und welcher Datenordner gelten |

Optionen für den ersten Befehl: `--refetch` schlägt jeden Sound neu nach, `--accept-missing` läuft auch nach drei
Sounds ohne Daten in Folge weiter (wenn sie wirklich gelöscht sind), und `--no-browser` öffnet die Seite nicht.

## Sprache

Die Meldungen gibt es auf Englisch und Deutsch. Das Tool richtet sich nach der Sprache deines Systems, außer du gibst
`--lang en` oder `--lang de` an oder setzt die Umgebungsvariable `TTS_LANG`. Die Auswahlseite richtet sich nach der
Sprache deines Browsers und hat oben einen Umschalter.

## Wo deine Daten liegen

Das Tool speichert alles auf deinem Rechner, in einem eigenen Ordner:

- Windows: `%LOCALAPPDATA%\tiktok-to-spotify`
- macOS: `~/Library/Application Support/tiktok-to-spotify`
- Linux: `$XDG_STATE_HOME/tiktok-to-spotify` oder `~/.local/state/tiktok-to-spotify`

Darin liegt der Ordner `data` mit deinen gespeicherten Sounds, den TikTok-Ausschnitten, den Covern und deinen
Entscheidungen. In `settings.env` stehen die Client-ID deiner Spotify-App und deine Wahl, wohin die Songs kommen.
`spotify_token.json` ist deine Spotify-Anmeldung. Die Anmeldung läuft über PKCE, deshalb gibt es kein Client Secret,
das du geheim halten müsstest.

Startest du das Tool aus einem Projektordner, der noch einen eigenen Ordner `data` oder eine `.env`-Datei hat, nutzt es
diese, solange der Ordner oben keine davon enthält. `status` und `check` zeigen, welche Einstellungsdatei und welcher
Datenordner gelten, und nennen die andere, wenn es beide gibt. Git ignoriert `data` und `.env`, und die
Spotify-Anmeldung bleibt im Ordner oben. So landet nichts davon aus Versehen in einem Commit.

Das Tool verbindet sich mit tiktok.com und den Medienservern von TikTok (immer eine Sound-Seite mit Ausschnitt und
Cover nach der anderen), mit open.spotify.com (die vorgeschlagenen Songs) und mit der Anmeldung und der Web API von
Spotify (deine Lieblingssongs oder Playlist, bei „Nur anzeigen“ entfällt das). Die Auswahlseite lädt den Spotify-Player erst, wenn du darauf klickst.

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

## Lizenz

MIT, siehe [LICENSE](LICENSE). Teile des Export-Lesers stammen aus SoundCache (MIT), Einzelheiten stehen in
[THIRD_PARTY.md](THIRD_PARTY.md).

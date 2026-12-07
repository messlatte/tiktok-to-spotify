# tiktok-to-spotify

[English](README.md)

Du hast auf TikTok Hunderte Sounds gespeichert und willst die Songs dahinter in einer Spotify-Playlist haben. Die
meisten Tools suchen dafür den Titel auf Spotify und nehmen den ersten Treffer. So landet oft die langsame Version in
der Playlist, obwohl du die schnelle gespeichert hast, oder ein Remix des Originals.

Dieses Tool fügt einen Song nur dann selbst hinzu, wenn alles auf dieselbe Aufnahme hindeutet: Es ist ein offizieller
TikTok-Sound (ein Song aus TikToks Musikbibliothek), den TikTok mit einem Spotify-Song verknüpft, die Titel stimmen
samt Version überein, und mindestens ein Künstler ist derselbe. Über alle anderen Sounds entscheidest du auf einer Seite, die auf deinem Rechner läuft. Dort
hörst du den TikTok-Ausschnitt neben dem Spotify-Vorschlag. In deine Playlist kommt erst etwas, wenn du die Liste
gesehen und zugestimmt hast.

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
- Spotify Premium. Du brauchst eine eigene Spotify-Entwickler-App, und Spotify lässt solche Apps nur für Besitzer mit
  Premium laufen. Eine gemeinsame App für alle geht nicht, weil eine App im Development Mode höchstens fünf Nutzer
  haben darf. Die Einrichtung führt dich durch das Anlegen deiner App, das dauert etwa fünf Minuten.
- Python 3.9 oder neuer und Node.js 18 oder neuer.
- Google Chrome oder den Browser, den Playwright installiert (`npx playwright install chromium`).

Es läuft unter Windows, macOS und Linux.

## Installieren

```sh
git clone https://github.com/messlatte/tiktok-to-spotify.git
cd tiktok-to-spotify
npm install
./tiktok-to-spotify check
```

Unter Windows schreibst du `.\tiktok-to-spotify.cmd` überall dort, wo in dieser Anleitung `./tiktok-to-spotify`
steht.

`check` zeigt dir, ob Python, Node.js, Playwright und ein Browser da sind.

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

### 3. Deine Spotify-App einrichten (einmal)

```sh
./tiktok-to-spotify setup
```

Die Einrichtung hat fünf Schritte: Premium, das Entwickler-Dashboard, das Anlegen der App mit der genauen
Redirect-Adresse, das Einfügen der Client-ID (das Tool prüft, ob sie die richtige Form hat) und eine Test-Anmeldung,
die die ganze Einrichtung prüft.

### 4. Die Songs hinzufügen

```sh
./tiktok-to-spotify add
```

Zuerst zeigt dir ein Probelauf, welche Songs in welche Playlist kämen. Geschrieben wird erst, wenn du mit Ja
antwortest. Songs, die schon in der Playlist stehen, kommen nicht noch einmal hinein. Das gilt auch für Songs, die
ein früherer Lauf hinzugefügt hat und die du seitdem dort entfernt hast.

Die Playlist heißt „TikTok Favoriten“. Mit `--playlist "Name"` nimmst du eine andere. Ohne `--playlist` fügt das Tool
weiter zu der Playlist hinzu, die es zuletzt benutzt hat, auch wenn du sie in Spotify umbenannt hast.

Das Tool bittet Spotify, die neue Playlist nicht in deinem Profil zu zeigen. Ganz privat können Apps eine Playlist
aber nicht anlegen: Wer den Link hat, kann sie öffnen. Willst du das ändern, öffne die Playlist in Spotify und wähl
„Auf privat umstellen“. Zeigt Spotify sie trotzdem in deinem Profil, sagt dir das Tool Bescheid.

## Befehle

| Befehl | Was er macht |
|---|---|
| `./tiktok-to-spotify <export>` | Export einlesen, jeden Sound nachschlagen, einordnen und die Auswahlseite öffnen |
| `./tiktok-to-spotify review` | Die Auswahlseite wieder öffnen (`--stop` beendet ihren Hintergrund-Server) |
| `./tiktok-to-spotify setup` | Deine eigene Spotify-App Schritt für Schritt einrichten |
| `./tiktok-to-spotify add` | Zeigen, was hinzugefügt würde, und es nach deiner Zustimmung hinzufügen (`--apply` fragt nicht nach, `--max N` begrenzt die Anzahl, `--playlist "Name"` wählt eine andere Playlist) |
| `./tiktok-to-spotify login` | Neu bei Spotify anmelden |
| `./tiktok-to-spotify status` | Zeigen, was erledigt ist und was als Nächstes kommt |
| `./tiktok-to-spotify check` | Python, Node.js, Playwright und den Browser prüfen |

Optionen für den ersten Befehl: `--refetch` schlägt jeden Sound neu nach, `--accept-missing` läuft auch nach drei
Sounds ohne Daten in Folge weiter (wenn sie wirklich gelöscht sind), und `--no-browser` öffnet die Seite nicht.

## Sprache

Die Meldungen gibt es auf Englisch und Deutsch. Das Tool richtet sich nach der Sprache deines Systems, außer du gibst
`--lang en` oder `--lang de` an oder setzt die Umgebungsvariable `TTS_LANG`. Die Auswahlseite richtet sich nach der
Sprache deines Browsers und hat oben einen Umschalter.

## Wo deine Daten liegen

Das Tool speichert alles auf deinem Rechner. Im Ordner `data` in diesem Verzeichnis liegen deine gespeicherten
Sounds, die TikTok-Ausschnitte, die Cover und deine Entscheidungen. Git ignoriert den Ordner. Deine
Spotify-Anmeldung liegt außerhalb davon, damit sie nicht aus Versehen in einem Commit landet:

- Windows: `%LOCALAPPDATA%\tiktok-to-spotify\spotify_token.json`
- macOS: `~/Library/Application Support/tiktok-to-spotify/spotify_token.json`
- Linux: `$XDG_STATE_HOME/tiktok-to-spotify/` oder `~/.local/state/tiktok-to-spotify/`

Die Client-ID deiner Spotify-App steht in `.env`, auch diese Datei ignoriert Git. Die Anmeldung läuft über PKCE,
deshalb gibt es kein Client Secret, das du geheim halten müsstest.

Das Tool verbindet sich mit tiktok.com und den Medienservern von TikTok (immer eine Sound-Seite mit Ausschnitt und
Cover nach der anderen), mit open.spotify.com (die vorgeschlagenen Songs) und mit der Anmeldung und der Web API von
Spotify (deine Playlist). Die Auswahlseite lädt den Spotify-Player erst, wenn du darauf klickst.

## Tests

```sh
pip install -r requirements-dev.txt
python -m pytest
npm test
```

Die Tests laufen gegen nachgebaute Server von TikTok und Spotify auf deinem Rechner und rufen die echten Dienste nie
auf.

## Lizenz

MIT, siehe [LICENSE](LICENSE). Teile des Export-Lesers stammen aus SoundCache (MIT), Einzelheiten stehen in
[THIRD_PARTY.md](THIRD_PARTY.md).

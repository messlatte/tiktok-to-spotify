# tiktok-to-spotify

[English](README.md)

Du hast auf TikTok Hunderte Sounds gespeichert und willst die Songs dahinter in einer Spotify-Playlist haben. Die
meisten Werkzeuge suchen dafür den Titel auf Spotify und nehmen den ersten Treffer. So landet oft die langsame
Fassung in der Playlist, obwohl du die schnelle gespeichert hast, oder ein Remix statt des Originals.

Dieses Werkzeug trägt einen Song nur dann selbst ein, wenn es dieselbe Aufnahme ist: TikTok verknüpft den Sound
selbst mit einem Spotify-Titel, und Titel, Fassung und Interpret stimmen überein. Über alle anderen Sounds
entscheidest du auf einer Seite, die auf deinem Rechner läuft. Dort hörst du den TikTok-Ausschnitt neben dem
Spotify-Vorschlag. In deine Playlist kommt erst etwas, wenn du die Liste gesehen und zugestimmt hast.

## Vorher wissen: die Risiken

- **TikToks Nutzungsbedingungen.** Um herauszufinden, welcher Song hinter einem Sound steckt, öffnet das Werkzeug
  die öffentliche Seite jedes Sounds auf tiktok.com in einem Browser ohne Fenster und liest, was die Seite lädt.
  TikToks Nutzungsbedingungen verbieten, Daten mit automatisierter Software von der Plattform zu holen, die TikTok
  nicht freigegeben hat (Abschnitt 4.5 in der EWR-Fassung vom Juli 2026; in anderen Regionen kann die Nummer anders
  sein). Wer das Werkzeug benutzt, verstößt gegen diese Regel. TikTok könnte deine IP-Adresse eine Zeit lang sperren.
  Die Nutzung geschieht auf eigenes Risiko.
- **Spotifys Regeln.** Das Werkzeug liest außerdem die öffentliche Spotify-Seite jedes vorgeschlagenen Titels, eine
  Seite pro Sekunde. Auch Spotifys Regeln für Nutzer verbieten, Informationen automatisiert von Spotify zu sammeln.
- **Bot-Erkennung.** Das Werkzeug meldet sich nicht bei TikTok an, benutzt keine Cookies von dir, verbirgt nicht,
  dass es ein Browser ohne Fenster ist, und löst keine Captchas. Zeigt TikTok ein Captcha, hält der Lauf an. Starte
  ihn ein paar Stunden später noch mal, dann macht er dort weiter. Bitte bau keine Stealth-Plugins oder
  Captcha-Löser ein.

Das Projekt gehört weder zu TikTok noch zu Spotify.

## Was du brauchst

- **Deinen TikTok-Datenexport** im JSON-Format. In der TikTok-App: Profil → ☰ → Einstellungen und Datenschutz →
  Konto → Deine Daten herunterladen. Wähl JSON, fordere die Daten an und lade die Datei herunter, sobald TikTok sie
  bereitgestellt hat. Das dauert ein paar Stunden bis Tage.
- **Spotify Premium.** Du brauchst eine eigene Spotify-Entwickler-App, und Spotify lässt solche Apps nur für
  Besitzer mit Premium laufen. Eine gemeinsame App für alle geht nicht, weil eine App im Development Mode höchstens
  fünf Nutzer haben darf. Die Einrichtung führt dich durch das Anlegen deiner App, das dauert etwa fünf Minuten.
- **Python 3.9 oder neuer** und **Node.js 18 oder neuer.**
- **Google Chrome** oder den Browser, den Playwright installiert (`npx playwright install chromium`).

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

Die Meldungen kommen auf Deutsch, wenn dein System auf Deutsch eingestellt ist. Sonst hängst du `--lang de` an.

**1. Export einlesen und jeden Sound nachschlagen.**

```sh
./tiktok-to-spotify ~/Downloads/user_data_tiktok.zip
```

Du kannst die .zip-Datei, den entpackten Ordner oder die JSON-Datei angeben. Zwischen zwei Sounds wartet das
Werkzeug vier bis acht Sekunden, bei tausend gespeicherten Sounds dauert es also ein paar Stunden. Du kannst
jederzeit mit Strg+C abbrechen; der nächste Lauf überspringt, was schon da ist. Am Ende öffnet sich die
Auswahlseite in deinem Browser.

**2. Auf der Auswahlseite entscheiden.** Sie läuft nur auf deinem Rechner (`http://127.0.0.1:8765`). Oben stehen
die exakten Treffer. Sie werden eingetragen, solange du nicht auf „Doch nicht“ klickst. Darunter stehen in
Gruppen die Sounds, über die du entscheidest, die wahrscheinlichen Treffer zuerst. Spiel den TikTok-Ausschnitt ab,
lade daneben den Spotify-Player und wähl dann Hinzufügen oder Überspringen. Kennst du den richtigen Song, füg seinen
Spotify-Link ein. Deine Entscheidungen werden sofort gespeichert. Du kannst die Seite also schließen und später mit
`./tiktok-to-spotify review` weitermachen.

**3. Deine Spotify-App einrichten (einmal).**

```sh
./tiktok-to-spotify setup
```

Die Einrichtung hat fünf Schritte und prüft jeden, bevor es weitergeht: Premium, das Entwickler-Dashboard, das
Anlegen der App mit der genauen Redirect-Adresse, das Einfügen der Client-ID und eine Test-Anmeldung.

**4. Die Songs eintragen.**

```sh
./tiktok-to-spotify add
```

Zuerst siehst du einen Probelauf, also welche Songs in welche Playlist kämen. Geschrieben wird erst, wenn du mit Ja
antwortest. Die Playlist heißt „TikTok Favoriten“ (ändern mit `--playlist "Name"`). Songs, die schon darin stehen
oder die ein früherer Lauf eingetragen hat, kommen nicht noch einmal hinein.

Manchmal legt Spotify eine neue Playlist öffentlich an, obwohl das Werkzeug eine private verlangt. Dann sagt es dir
Bescheid. Öffne die Playlist in Spotify und wähl „Auf privat umstellen“.

## Befehle

| Befehl | Was er macht |
|---|---|
| `./tiktok-to-spotify <export>` | Export einlesen, jeden Sound nachschlagen, einordnen und die Auswahlseite öffnen |
| `./tiktok-to-spotify review` | Die Auswahlseite wieder öffnen (`--stop` beendet ihren Hintergrund-Server) |
| `./tiktok-to-spotify setup` | Deine eigene Spotify-App Schritt für Schritt einrichten |
| `./tiktok-to-spotify add` | Zeigen, was eingetragen würde, und es nach deiner Zustimmung eintragen (`--apply` fragt nicht nach, `--max N` begrenzt die Anzahl) |
| `./tiktok-to-spotify login` | Neu bei Spotify anmelden |
| `./tiktok-to-spotify status` | Zeigen, was erledigt ist und was als Nächstes kommt |
| `./tiktok-to-spotify check` | Python, Node.js, Playwright und den Browser prüfen |

Optionen für den ersten Befehl: `--refetch` schlägt jeden Sound neu nach, `--accept-missing` läuft auch nach drei
Sounds ohne Daten in Folge weiter (wenn sie wirklich gelöscht sind), `--no-browser` öffnet die Seite nicht.

## Sprache

Die Meldungen gibt es auf Englisch und Deutsch. Das Werkzeug richtet sich nach der Sprache deines Systems; `--lang en`
oder `--lang de` gehen vor, ebenso die Umgebungsvariable `TTS_LANG`. Die Auswahlseite richtet sich nach der Sprache
deines Browsers und hat oben einen Umschalter.

## Wo deine Daten bleiben

Alles bleibt auf deinem Rechner. Im Ordner `data` in diesem Verzeichnis liegen deine gespeicherten Sounds, die
TikTok-Ausschnitte, die Cover und deine Entscheidungen. Git ignoriert den Ordner. Deine Spotify-Anmeldung liegt
außerhalb davon, damit sie nicht aus Versehen in einem Commit landet:

- Windows: `%LOCALAPPDATA%\tiktok-to-spotify\spotify_token.json`
- macOS: `~/Library/Application Support/tiktok-to-spotify/spotify_token.json`
- Linux: `$XDG_STATE_HOME/tiktok-to-spotify/` oder `~/.local/state/tiktok-to-spotify/`

Die Client-ID deiner Spotify-App steht in `.env`, auch diese Datei ignoriert Git. Die Anmeldung läuft über PKCE,
deshalb gibt es kein Client Secret, das du geheim halten müsstest.

Verbindungen nach außen: Das Werkzeug fragt tiktok.com (immer eine Sound-Seite nach der anderen), open.spotify.com
(die vorgeschlagenen Titel) und die Spotify Web API (deine Anmeldung und deine Playlist). Die Auswahlseite lädt den
Spotify-Player erst, wenn du darauf klickst.

## Tests

```sh
pip install -r requirements-dev.txt
python -m pytest
npm test
```

Die Tests laufen gegen nachgebaute Server von TikTok und Spotify auf deinem Rechner und rufen die echten Dienste nie
auf.

## Lizenz

MIT, siehe [LICENSE](LICENSE). Teile des Export-Lesers stammen aus SoundCache (MIT); Einzelheiten in
[THIRD_PARTY.md](THIRD_PARTY.md).

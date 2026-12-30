# Applire

[English](README.md)

**Bewerbungen, zu denen du im Gespräch stehen kannst.** Du gibst Applire deine alten Lebensläufe und eine Stellenanzeige. Applire fragt nach, was fehlt, und schreibt Lebenslauf und Anschreiben für genau diese Stelle. Du siehst zu jeder Zeile, worauf sie beruht.

![Die Anzeige, markiert, daneben eine Frage](docs/images/de-talk.png)

**Alle Lebensläufe in einem Profil.** Leg alle Lebensläufe ab, die du hast, deutsch oder englisch, PDF, Word oder abfotografiert. Applire macht daraus ein Profil. Wo sie sich widersprechen, fragt es dich einmal.

**Applire fragt nach.** Es markiert in der Anzeige, was du schon belegst, und fragt nach dem Rest, eine Frage nach der anderen. Was du erzählst, bleibt für die nächste Bewerbung. Was du nicht kannst, sagst du mit einem Klick, und es kommt nicht in deine Unterlagen.

**Nichts Erfundenes.** Klick auf eine Zeile, und du siehst, worauf sie beruht: den Satz aus deinem Lebenslauf oder deine eigene Antwort. Findet Applire keinen Beleg, berichtigt oder streicht es die Zeile.

![Eine Zeile im Lebenslauf mit ihrem Beleg](docs/images/de-documents.png)

**In den Farben der Firma.** Vier Vorlagen für Lebenslauf und Anschreiben, als PDF, Word oder Text. Applire liest das fertige PDF noch einmal so, wie es Bewerbungssoftware tut, und zeigt dir, was dort ankommt.

Applire ist noch eine Beta. Es gibt Version 0.48 und älter weiterhin auf dem Branch [`0.x`](https://github.com/Applire/Applire/tree/0.x). Wer sie nutzt, liest vor dem Wechsel die [Hinweise zum Umstieg](CHANGELOG.md).

## Loslegen

Zum Schreiben braucht Applire einen KI-Dienst. Bei den meisten legst du ein Konto an und zahlst nach Verbrauch, [wenige Cent bis einen halben Dollar](#welche-ki) je Bewerbung. Das Beispiel geht ohne.

### Als App für Mac und Windows

Lade unter [Releases](https://github.com/Applire/Applire/releases) bei „Assets“ die Datei für deinen Rechner herunter.

- **Mac:** Öffne die Datei und zieh Applire in den Ordner „Programme“. Das geht ab macOS 13 und mit Apple-Chip (M1 oder neuer). Mit Intel-Chip mach bei [Docker oder Python](#unter-linux-auf-einem-server-oder-einem-mac-mit-intel-chip) weiter.
- **Windows:** Öffne die Datei und folge der Installation.

**Beim ersten Mal und nach jeder neuen Version zögert dein System.** Applire hat noch kein bezahltes Zertifikat von Apple oder Microsoft, deshalb kennen sie den Absender nicht. Mach nur weiter, wenn die Datei von der Seite oben stammt.

- **Mac:** Öffne Applire und schließ die Meldung. Geh dann in die Systemeinstellungen zu „Datenschutz & Sicherheit“, scroll nach unten und wähl „Dennoch öffnen“.
- **Windows:** Wähl „Weitere Informationen“, dann „Trotzdem ausführen“.

Applire öffnet sich im Browser. Es läuft weiter, wenn du die Seite schließt, und ein erneutes Öffnen der App bringt dich zurück. Beenden kannst du es im Menü oben rechts. Deine Daten liegen nicht in der App: Wenn du sie aktualisierst oder löschst, bleiben sie, wo sie sind (`~/.local/share/applire` auf dem Mac, `%LOCALAPPDATA%\applire` unter Windows). Beende Applire auf dem Mac, bevor du es ersetzt.

### Unter Linux, auf einem Server oder einem Mac mit Intel-Chip

**Mit Docker**, in einem neuen Ordner. Der zweite Befehl denkt sich ein Passwort aus und zeigt es dir. Applire fragt im Browser danach. Du kannst in der Datei `.env` auch ein eigenes eintragen, mit mindestens zehn Zeichen.

```bash
curl -LO https://github.com/Applire/Applire/releases/latest/download/docker-compose.yml
```

```bash
echo "APPLIRE_PASSWORD=$(openssl rand -hex 8)" > .env && cat .env
```

```bash
docker compose up -d
```

Nach ein paar Sekunden findest du Applire unter <http://localhost:8484>. `docker compose stop` hält es an. Für eine neue Version führ den ersten und den letzten Befehl noch einmal aus.

**Mit Python** über [uv](https://docs.astral.sh/uv/), das auch gleich das passende Python holt:

```bash
uv tool install https://github.com/Applire/Applire/releases/download/v0.50.5/applire-0.50.5-py3-none-any.whl
```

```bash
applire
```

Applire öffnet sich im Browser. Lass das Terminal offen, Strg+C beendet Applire. Kennt das Terminal den Befehl `applire` nicht, führ `uv tool update-shell` aus und öffne ein neues. Für eine neue Version schau wieder hier vorbei: Der erste Befehl nennt sie dann.

Bei beiden Wegen bleiben deine Daten beim Aktualisieren erhalten. Wie du Applire aus dem Quellcode baust, steht in [CONTRIBUTING.md](CONTRIBUTING.md).

## Welche KI?

Applire braucht ein Sprachmodell. Du wählst den Anbieter in der App und trägst dort deinen Schlüssel ein, eine Art Passwort, das du vom Anbieter bekommst: OpenRouter, Anthropic, OpenAI, Mistral (EU), Requesty (EU), Ollama auf deinem eigenen Rechner oder jeder andere Dienst mit OpenAI-kompatibler Schnittstelle.

Gemessen im Dezember 2026 mit drei erfundenen Personen ([so geht das](bench/README.md)). Die Kosten gelten für eine ganze Bewerbung, vom Einlesen der Lebensläufe bis zum Anschreiben:

| Modell | Kosten | Eindruck |
| --- | --- | --- |
| Claude Sonnet 5.6 | 0,35 bis 0,50 $ | die besten Texte, in den letzten drei Läufen nichts Erfundenes gefunden |
| GPT-6.1 Terra | 0,08 bis 0,13 $ | knapp dahinter |
| GPT-6.2 Sol | nicht gemessen, pro Wort doppelt so teuer wie Terra | in zwei Läufen nichts Erfundenes gefunden |
| Claude Haiku 5.5 | 0,03 bis 0,05 $ | erstaunlich nah dran, lies das Ergebnis etwas genauer |
| Mistral 5 Flash | rund 0,02 $ | brauchbare Unterlagen in drei bis fünf Minuten, übertreibt gelegentlich |
| Mistral Medium 3.5 | nicht gemessen | sehr schnell, gab aber in beiden Läufen eine Dauer falsch an |
| Mistral Large 4 | rund 0,25 $ | zwölf Minuten für eine Bewerbung, und es übertreibt |

Modelle auf dem eigenen Rechner haben wir nicht gemessen. Rechne bei kleinen mit schwächeren Texten. Die Belegprüfung gilt für alle Modelle gleich. Ob eine Zeile auch richtig *gemeint* ist, kannst am Ende nur du sagen: Lies alles, bevor du es verschickst.

## Mit einem KI-Agenten

Applire spricht MCP. Dein Agent kann Stellen anlegen, dir die offenen Fragen im Chat stellen und Unterlagen schreiben lassen. Verbinde ihn im Profil unter „Agenten“, Applire zeigt dir dort, was du bei ihm einfügst.

Was dein Agent über dich notiert, zählt erst, wenn du es in Applire bestätigt hast. Mehr dazu in [docs/MCP.md](docs/MCP.md).

## Deine Daten

Alles liegt in einer Datei auf dem Rechner, auf dem Applire läuft. Der Text deiner Unterlagen, deine Antworten und die Anzeige gehen an den Anbieter, den du gewählt hast, sonst nirgendwohin. Mit Ollama bleiben sie bei dir. Applire öffnet den Link zu einer Anzeige, den du ihm gibst, und für die Farben die Website der Firma. Beide sehen deine IP-Adresse, aber nicht deine Unterlagen. Keine Statistik. Wenn du es erlaubst, fragt Applire bei GitHub nach einer neueren Version, einmal am Tag und wenn du die Einstellungen öffnest; GitHub sieht dabei deine IP-Adresse. Mehr dazu in [SECURITY.md](SECURITY.md).

PDF- und Word-Dateien sind in ihren Metadaten als KI-generiert gekennzeichnet. So verlangt es Artikel 50 der EU-KI-Verordnung von Programmen wie diesem. Auf der Seite selbst steht nichts.

## Auf einem Server

Die Docker-Variante lauscht nur auf dem eigenen Rechner. Stell einen Reverse Proxy mit HTTPS davor, zum Beispiel Caddy:

```
bewerbung.example.org {
    reverse_proxy 127.0.0.1:8484
}
```

Es gibt ein Passwort für alle. Wer es kennt, sieht alle Profile. Das passt für dich, für eine Familie oder eine kleine Beratungsstelle, nicht für Fremde.

| Variable | Wofür |
| --- | --- |
| `APPLIRE_PASSWORD` | Pflicht, sobald Applire von anderen Rechnern erreichbar ist |
| `APPLIRE_DATA` | Ordner für die Datenbank |
| `APPLIRE_PROVIDER`, `APPLIRE_API_KEY`, `APPLIRE_MODEL`, `APPLIRE_BASE_URL` | legen das Modell fest, statt es in der App zu wählen |
| `APPLIRE_HOST`, `APPLIRE_PORT` | Adresse und Port, normalerweise `127.0.0.1` und `8484` |

**Sicherung:** Beende Applire und kopiere den Datenordner, unter Linux `~/.local/share/applire`. Mit Docker, im Ordner mit der `docker-compose.yml`:

```bash
docker compose stop && docker compose run --rm -T --entrypoint tar applire -c -C /data . > applire-backup.tar && docker compose start
```

So spielst du die Sicherung zurück. Das ersetzt alles, was jetzt da ist:

```bash
docker compose stop && docker compose run --rm -T --entrypoint sh applire -c 'rm -rf /data/* && tar -x -C /data' < applire-backup.tar && docker compose start
```

## Mitmachen

[So ist Applire gebaut](docs/ARCHITECTURE.md), [so machst du mit](CONTRIBUTING.md). Lizenz: [AGPL-3.0](LICENSE).

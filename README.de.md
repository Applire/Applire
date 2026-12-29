# Applire

[English](README.md)

**Bewerbungen, die auch im Gespräch halten.** Du gibst Applire deine alten Lebensläufe und eine Stellenanzeige. Applire fragt nach, was fehlt, und schreibt Lebenslauf und Anschreiben für genau diese Stelle. Jede Zeile hat einen Beleg.

![Die Anzeige, markiert, daneben eine Frage](docs/images/de-talk.png)

**Ein Profil statt fünf Versionen.** Leg alle Lebensläufe ab, die du hast, deutsch oder englisch, PDF, Word oder abfotografiert. Applire macht daraus ein Profil. Wo sie sich widersprechen, fragt es dich einmal.

**Ein Gespräch statt einer Mängelliste.** Applire markiert in der Anzeige, was du schon belegst, und fragt nach dem Rest, eine Frage nach der anderen. Was du erzählst, bleibt für die nächste Bewerbung. Was du nicht kannst, sagst du mit einem Klick, und es taucht nirgends auf.

**Nichts Erfundenes.** Klick auf eine Zeile, und du siehst, worauf sie beruht: den Satz aus deinem Lebenslauf oder deine eigene Antwort. Zeilen ohne Beleg schaffen es nicht aufs Papier.

![Eine Zeile im Lebenslauf mit ihrem Beleg](docs/images/de-documents.png)

**In den Farben der Firma.** Vier Vorlagen für Lebenslauf und Anschreiben, als PDF, Word oder Text. Applire liest das fertige PDF noch einmal so, wie es Bewerbungssoftware tut, und zeigt dir, was dort ankommt.

Applire ist noch eine Beta. Es gibt Version 0.48 und älter weiterhin auf dem Branch [`0.x`](https://github.com/Applire/Applire/tree/0.x). Wer sie nutzt, liest vor dem Wechsel die [Hinweise zum Umstieg](CHANGELOG.md).

## Loslegen

### Als App für Mac und Windows

Lade unter [Releases](https://github.com/Applire/Applire/releases) bei „Assets“ die Datei für deinen Rechner herunter.

- **Mac:** Öffne die Datei und zieh Applire in den Ordner „Programme“. Das geht ab macOS 13 und mit Apple-Chip (M1 oder neuer). Mit Intel-Chip mach bei [Docker oder Python](#unter-linux-auf-einem-server-oder-einem-mac-mit-intel-chip) weiter.
- **Windows:** Öffne die Datei und folge der Installation.

**Beim ersten Mal und nach jeder neuen Version zögert dein System.** Applire hat noch kein bezahltes Zertifikat von Apple oder Microsoft, deshalb kennen sie den Absender nicht. Mach nur weiter, wenn die Datei von der Seite oben stammt.

- **Mac:** Öffne Applire und schließ die Meldung. Geh dann in die Systemeinstellungen zu „Datenschutz & Sicherheit“, scroll nach unten und wähl „Dennoch öffnen“.
- **Windows:** Wähl „Weitere Informationen“, dann „Trotzdem ausführen“.

Applire öffnet sich im Browser. Es läuft weiter, wenn du die Seite schließt, und ein erneutes Öffnen der App bringt dich zurück. Beenden kannst du es im Menü oben rechts. Deine Daten liegen nicht in der App: Wenn du sie aktualisierst oder löschst, bleiben sie, wo sie sind (`~/.local/share/applire` auf dem Mac, `%LOCALAPPDATA%\applire` unter Windows). Beende Applire auf dem Mac, bevor du es ersetzt.

### Unter Linux, auf einem Server oder einem Mac mit Intel-Chip

**Mit Docker**, in einem neuen Ordner:

```bash
curl -LO https://github.com/Applire/Applire/releases/latest/download/docker-compose.yml
```

```bash
APPLIRE_PASSWORD='mindestens zehn Zeichen' docker compose up -d
```

**Mit Python** über [uv](https://docs.astral.sh/uv/), das auch gleich das passende Python holt:

```bash
uv tool install https://github.com/Applire/Applire/releases/download/v0.50.2/applire-0.50.2-py3-none-any.whl
```

```bash
applire
```

Für eine neue Version führ dieselben Befehle noch einmal aus. Deine Daten bleiben. Wie du Applire aus dem Quellcode baust, steht in [CONTRIBUTING.md](CONTRIBUTING.md).

Dann öffne <http://localhost:8484>. Mit „Erst mal ein Beispiel ansehen“ kannst du dich umsehen, bevor du etwas einrichtest.

## Welche KI?

Applire braucht ein Sprachmodell. Du wählst den Anbieter in der App und trägst dort deinen Schlüssel ein: OpenRouter, Anthropic, OpenAI, Mistral (EU), Requesty (EU), Ollama auf deinem eigenen Rechner oder jeder andere Dienst mit OpenAI-kompatibler Schnittstelle.

Gemessen im Dezember 2026 mit drei erfundenen Personen ([so geht das](bench/README.md)). Die Kosten gelten für eine ganze Bewerbung, vom Einlesen der Lebensläufe bis zum Anschreiben:

| Modell | Kosten | Eindruck |
| --- | --- | --- |
| Claude Sonnet 5.6 | 0,35 bis 0,50 $ | die besten Texte, in den letzten drei Läufen nichts Erfundenes gefunden |
| GPT-6.1 Terra | 0,08 bis 0,13 $ | knapp dahinter |
| GPT-6.2 Sol | nicht gemessen, pro Wort doppelt so teuer wie Terra | in zwei Läufen nichts Erfundenes gefunden |
| Claude Haiku 5.5 | 0,03 bis 0,05 $ | erstaunlich nah dran, lies das Ergebnis etwas genauer |
| Mistral 5 Flash | rund 0,02 $ | brauchbare Unterlagen in drei bis fünf Minuten, übertreibt gelegentlich einen Satz |
| Mistral Medium 3.5 | nicht gemessen | sehr schnell, gab aber in beiden Läufen eine Dauer falsch an |
| Mistral Large 4 | rund 0,25 $ | zwölf Minuten für eine Bewerbung, und es übertreibt |

Modelle auf dem eigenen Rechner haben wir nicht gemessen. Rechne bei kleinen mit schwächeren Texten. Die Belegprüfung gilt für alle Modelle gleich. Ob eine Zeile auch richtig *gemeint* ist, kannst am Ende nur du sagen: Lies alles, bevor du es verschickst.

## Mit einem KI-Agenten

Applire spricht MCP. Dein Agent kann Stellen anlegen, dir die offenen Fragen im Chat stellen und Unterlagen schreiben lassen. Verbinde ihn im Profil unter „Agenten“, Applire zeigt dir dort, was du bei ihm einfügst.

Dein Agent überbringt deine Worte, er ist nie ihre Quelle: Was er über dich notiert, zählt erst, wenn du es in Applire bestätigt hast. Mehr dazu in [docs/MCP.md](docs/MCP.md).

## Deine Daten

Alles liegt in einer Datei auf dem Rechner, auf dem Applire läuft. Der Text deiner Unterlagen, deine Antworten und die Anzeige gehen an den Anbieter, den du gewählt hast, sonst nirgendwohin. Mit Ollama bleibt alles bei dir. Keine Statistik. Wenn du es erlaubst, fragt Applire einmal am Tag bei GitHub nach einer neueren Version; GitHub sieht dabei deine IP-Adresse. Mehr dazu in [SECURITY.md](SECURITY.md).

PDF- und Word-Dateien tragen in ihren Metadaten den Hinweis, dass KI beim Schreiben geholfen hat. So verlangt es Artikel 50 der EU-KI-Verordnung von Programmen wie diesem. Auf der Seite selbst steht nichts.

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

**Sicherung:** Halte Applire an und kopiere den Datenordner. Applire nennt ihn dir beim Start. Mit Docker:

```bash
docker compose stop && docker compose cp applire:/data ./sicherung && docker compose start
```

## Mitmachen

[So ist Applire gebaut](docs/ARCHITECTURE.md), [so machst du mit](CONTRIBUTING.md). Lizenz: [AGPL-3.0](LICENSE).

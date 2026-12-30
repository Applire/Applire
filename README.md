# Applire

[Deutsch](README.de.md)

**Applications that hold up in the interview.** You give Applire your old CVs and a job ad. It asks about what is missing, then writes a CV and a cover letter for exactly this job. You can see what each line rests on.

![The ad, marked up, next to a question](docs/images/en-talk.png)

**All your CVs in one profile.** Drop in every CV you have, German or English, PDF, Word or a photo of a printout. Applire turns them into one profile. Where they contradict each other, it asks you once.

**Applire asks.** It marks what you already have in the ad itself and asks about the rest, one question at a time. What you tell it is kept for the next application. What you cannot do takes one click to say, and it stays out of your documents.

**Nothing invented.** Click a line and you see what it rests on: the sentence from your CV, or your own answer. Where Applire finds no evidence, it corrects the line or takes it out.

![A line in the CV with its evidence](docs/images/en-documents.png)

**In the company's colours.** Four templates for CV and letter, as PDF, Word or plain text. Applire reads the finished PDF back the way applicant tracking software does and shows you what arrives.

Applire is still a beta. Version 0.48 and older remain available on the branch [`0.x`](https://github.com/Applire/Applire/tree/0.x). If you use it, read the [upgrade notes](CHANGELOG.md) before you switch.

## Getting started

To write, Applire needs an AI service. With most of them you open an account and pay for what you use, [a few cents to half a dollar](#which-ai) per application. The example works without one.

### As an app, for Mac and Windows

Download the file for your computer from the [releases](https://github.com/Applire/Applire/releases), under "Assets".

- **Mac:** Open the file and drag Applire into Applications. This needs macOS 13 and an Apple chip (M1 or newer). With an Intel chip, go on to [Docker or Python](#on-linux-a-server-or-a-mac-with-an-intel-chip).
- **Windows:** Open the file and follow the installer.

**The first time, and again with every new version, your system will hesitate.** Applire does not carry a paid certificate from Apple or Microsoft yet, so they do not know who made it. Only go on if the file comes from the page above.

- **Mac:** Open Applire and dismiss the message. Then go to System Settings, Privacy & Security, scroll down and choose "Open Anyway".
- **Windows:** Choose "More info", then "Run anyway".

Applire opens in your browser. It keeps running when you close the page, and opening the app again takes you back. To quit, use the menu at the top right. Your data is not in the app: updating or deleting it leaves your data where it is (`~/.local/share/applire` on a Mac, `%LOCALAPPDATA%\applire` on Windows). Quit Applire before you replace it on a Mac.

### On Linux, a server or a Mac with an Intel chip

**With Docker**, in a new folder. The second command makes up a password and shows it to you. Applire asks for it in the browser. You can put your own into the file `.env` instead, with at least ten characters.

```bash
curl -LO https://github.com/Applire/Applire/releases/latest/download/docker-compose.yml
```

```bash
echo "APPLIRE_PASSWORD=$(openssl rand -hex 8)" > .env && cat .env
```

```bash
docker compose up -d
```

After a few seconds, Applire is at <http://localhost:8484>. `docker compose stop` stops it. For a new version, run the first and the last command again.

**With Python**, using [uv](https://docs.astral.sh/uv/), which also gets the right Python:

```bash
uv tool install https://github.com/Applire/Applire/releases/download/v0.50.5/applire-0.50.5-py3-none-any.whl
```

```bash
applire
```

Applire opens in your browser. Leave the terminal open; Ctrl+C stops Applire. If the terminal does not know `applire`, run `uv tool update-shell` and open a new one. For a new version, come back here: the first command then names it.

Either way, your data stays when you update. To build Applire from its source, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Which AI?

Applire needs a language model. You choose the provider in the app and enter your key there, a kind of password you get from them: OpenRouter, Anthropic, OpenAI, Mistral (EU), Requesty (EU), Ollama on your own computer, or any other service with an OpenAI-compatible interface.

Measured in December 2026 with three invented people ([this is how](bench/README.md)). The cost is for a whole application, from reading the CVs to the finished letter:

| Model | Cost | Impression |
| --- | --- | --- |
| Claude Sonnet 5.6 | $0.35 to $0.50 | the best writing, nothing invented found in the last three runs |
| GPT-6.1 Terra | $0.08 to $0.13 | close behind |
| GPT-6.2 Sol | not measured, a word costs twice as much as with Terra | nothing invented found in two runs |
| Claude Haiku 5.5 | $0.03 to $0.05 | surprisingly close, read the result a little more carefully |
| Mistral 5 Flash | about 0.02 $ | usable documents in three to five minutes, now and then a sentence too strong |
| Mistral Medium 3.5 | not measured | very fast, but got lengths of time wrong in both runs |
| Mistral Large 4 | about $0.25 | twelve minutes for one application, and it exaggerated |

We have not measured models running on your own computer. Expect weaker writing from small ones. The evidence check is the same for every model. Whether a line is also *meant* right, only you can say in the end: read everything before you send it.

## With an AI agent

Applire speaks MCP. Your agent can add jobs, ask you the open questions in a chat and have documents written. Connect it in your profile under "Agents", where Applire shows you what to paste.

What your agent notes about you counts once you have confirmed it in Applire. More in [docs/MCP.md](docs/MCP.md).

## Your data

Everything is in one file on the computer Applire runs on. The text of your documents, your answers and the ad go to the provider you chose, and nowhere else. With Ollama they stay with you. Applire opens the link to an ad you give it, and the website of the company for its colours; both see your IP address, not your documents. No statistics. If you allow it, Applire asks GitHub once a day, and when you open the settings, whether there is a newer version; GitHub then sees your IP address. More in [SECURITY.md](SECURITY.md).

PDF and Word files are marked as AI-generated in their metadata. Article 50 of the EU AI Act asks this of programs like this one. Nothing shows on the page itself.

## On a server

The Docker setup listens only on the machine itself. Put a reverse proxy with HTTPS in front, for example Caddy:

```
jobs.example.org {
    reverse_proxy 127.0.0.1:8484
}
```

There is one password for everyone. Whoever knows it sees every profile. That suits you, a family or a small counselling office, not strangers.

| Variable | What for |
| --- | --- |
| `APPLIRE_PASSWORD` | required as soon as other computers can reach Applire |
| `APPLIRE_DATA` | folder for the database |
| `APPLIRE_PROVIDER`, `APPLIRE_API_KEY`, `APPLIRE_MODEL`, `APPLIRE_BASE_URL` | fix the model instead of choosing it in the app |
| `APPLIRE_HOST`, `APPLIRE_PORT` | address and port, normally `127.0.0.1` and `8484` |

**Backup:** stop Applire and copy the data folder, on Linux `~/.local/share/applire`. With Docker, in the folder with the `docker-compose.yml`:

```bash
docker compose stop && docker compose run --rm -T --entrypoint tar applire -c -C /data . > applire-backup.tar && docker compose start
```

This puts the backup back and replaces everything that is there now:

```bash
docker compose stop && docker compose run --rm -T --entrypoint sh applire -c 'rm -rf /data/* && tar -x -C /data' < applire-backup.tar && docker compose start
```

## Taking part

[How Applire is built](docs/ARCHITECTURE.md), [how to contribute](CONTRIBUTING.md). Licence: [AGPL-3.0](LICENSE).

# Applire

[Deutsch](README.de.md)

**Applications that hold up in the interview.** You give Applire your old CVs and a job ad. It asks about what is missing, then writes a CV and a cover letter for exactly this job. Every line has its evidence.

![The ad, marked up, next to a question](docs/images/en-talk.png)

**One profile instead of five versions.** Drop in every CV you have, German or English, PDF, Word or a photo of a printout. Applire turns them into one profile. Where they contradict each other, it asks you once.

**A conversation instead of a list of flaws.** Applire marks what you already have in the ad itself and asks about the rest, one question at a time. What you tell it is kept for the next application. What you cannot do takes one click to say, and it will not appear anywhere.

**Nothing invented.** Click a line and you see what it rests on: the sentence from your CV, or your own answer. Lines without evidence do not make it onto the page.

![A line in the CV with its evidence](docs/images/en-documents.png)

**In the company's colours.** Four templates for CV and letter, as PDF, Word or plain text. Applire reads the finished PDF back the way applicant tracking software does and shows you what arrives.

Applire is still a beta. Version 0.48 and older remain available on the branch [`0.x`](https://github.com/Applire/Applire/tree/0.x). If you use it, read the [upgrade notes](CHANGELOG.md) before you switch.

## Getting started

### As an app, for Mac and Windows

Download the file for your computer from the [releases](https://github.com/Applire/Applire/releases), under "Assets".

- **Mac:** Open the file and drag Applire into Applications. This needs macOS 13 and an Apple chip (M1 or newer). With an Intel chip, go on to [Docker or Python](#on-linux-a-server-or-a-mac-with-an-intel-chip).
- **Windows:** Open the file and follow the installer.

**The first time, and again with every new version, your system will hesitate.** Applire does not carry a paid certificate from Apple or Microsoft yet, so they do not know who made it. Only go on if the file comes from the page above.

- **Mac:** Open Applire and dismiss the message. Then go to System Settings, Privacy & Security, scroll down and choose "Open Anyway".
- **Windows:** Choose "More info", then "Run anyway".

Applire opens in your browser. It keeps running when you close the page, and opening the app again takes you back. To quit, use the menu at the top right. Your data is not in the app: updating or deleting it leaves your data where it is (`~/.local/share/applire` on a Mac, `%LOCALAPPDATA%\applire` on Windows). Quit Applire before you replace it on a Mac.

### On Linux, a server or a Mac with an Intel chip

**With Docker**, in a new folder:

```bash
curl -LO https://github.com/Applire/Applire/releases/latest/download/docker-compose.yml
```

```bash
APPLIRE_PASSWORD='at least ten characters' docker compose up -d
```

**With Python**, using [uv](https://docs.astral.sh/uv/), which also gets the right Python:

```bash
uv tool install https://github.com/Applire/Applire/releases/download/v0.50.2/applire-0.50.2-py3-none-any.whl
```

```bash
applire
```

For a new version, run the same commands again. Your data stays. To build Applire from its source, see [CONTRIBUTING.md](CONTRIBUTING.md).

Then open <http://localhost:8484>. "Look at an example first" lets you look around before you set anything up.

## Which AI?

Applire needs a language model. You choose the provider in the app and enter your key there: OpenRouter, Anthropic, OpenAI, Mistral (EU), Requesty (EU), Ollama on your own computer, or any other service with an OpenAI-compatible interface.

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

Your agent carries your words, it is never their source: what it notes about you counts once you have confirmed it in Applire. More in [docs/MCP.md](docs/MCP.md).

## Your data

Everything is in one file on the computer Applire runs on. The text of your documents, your answers and the ad go to the provider you chose, and nowhere else. With Ollama it all stays with you. No statistics. If you allow it, Applire asks GitHub once a day whether there is a newer version; GitHub then sees your IP address. More in [SECURITY.md](SECURITY.md).

PDF and Word files say in their metadata that AI helped to write them. Article 50 of the EU AI Act asks this of programs like this one. Nothing shows on the page itself.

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

**Backup:** stop Applire and copy the data folder. Applire prints where it is when it starts. With Docker:

```bash
docker compose stop && docker compose cp applire:/data ./backup && docker compose start
```

## Taking part

[How Applire is built](docs/ARCHITECTURE.md), [how to contribute](CONTRIBUTING.md). Licence: [AGPL-3.0](LICENSE).

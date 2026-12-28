# Applire for agents

Applire has an MCP endpoint at `/mcp`. An agent that connects there works for one person.

## Connecting

In Applire: Profile, Agents, "Connect an agent". Give it a name; its notes will carry it. Then choose which agent it is, and Applire shows what to paste there. The key is shown once.

**Claude Code and others that take an address:**

```bash
claude mcp add --transport http applire http://localhost:8484/mcp --header "Authorization: Bearer applire_…"
```

**Claude Desktop, and other agents that start a program,** take a `command` instead of an address. The program is Applire itself, as a bridge: it passes messages on and opens neither a second Applire nor a browser. Applire has to be running.

```json
{
  "mcpServers": {
    "applire": {
      "command": "/Applications/Applire.app/Contents/MacOS/Applire",
      "args": ["mcp"],
      "env": { "APPLIRE_URL": "http://localhost:8484", "APPLIRE_KEY": "applire_…" }
    }
  }
}
```

In Claude Desktop: Settings, Developer, "Edit Config". If the file already has `mcpServers`, add only the `applire` part to it. Then quit Claude Desktop and open it again.

The `command` is the full path, because these agents often do not find programs by name. Applire fills in its own. **If Applire runs in Docker or on another computer,** that path would not exist where the agent is, so Applire leaves it to you. Install Applire on the agent's computer as well, the app or the package, and enter its path:

| | |
| --- | --- |
| App on a Mac | `/Applications/Applire.app/Contents/MacOS/Applire` |
| App on Windows | `C:\\Users\\you\\AppData\\Local\\Programs\\Applire\\Applire.exe`, with double backslashes in the file |
| Package | what `which applire` says, or on Windows `where applire` |

`APPLIRE_URL` is the address of the Applire that has your data. Services that insist on OAuth instead of a key in a header cannot connect yet.

## The tools

| Tool | What it does |
| --- | --- |
| `applire_overview` | the person's career and all applications |
| `applire_read_profile` | every entry with its id and the words it rests on, and which suggestions wait |
| `applire_suggest_correction` | prepares a correction to the profile, for the person to take over |
| `applire_add_job` | starts an application from a link or the text of an ad |
| `applire_read_application` | what the ad asks for, what is shown, what is still open |
| `applire_note_answer` | passes on what the person said, for them to confirm |
| `applire_write_documents` | writes CV and letter from everything confirmed |
| `applire_read_documents` | both as text, with the evidence for each line if asked |
| `applire_change_document` | changes wording, length or emphasis |
| `applire_download` | a link to the file that works for 15 minutes |
| `applire_set_status` | sent, interview, offer, closed |

## Correcting the profile

An agent that finds a mistake clears it up with the person and prepares the correction: reword an entry, join entries that are one, remove one, or add a fact, skill, language or certificate. It passes on what the person said (`words`). On the profile page they see before, after and those words, and accept or decline, one by one or all at once. Until then neither the profile nor a document changes.

- **Refused, with the reason,** is what neither the entry's evidence nor the person's words say: numbers, dates, names, employers, tools and titles, a bigger part than was told, a "helped", "a bit" or "not yet" that has gone missing, in German and English alike, and whatever the person has denied or ruled out. A word that might be a name counts as one. Names of skills and certificates have to be the person's words exactly.
- **Marked** are other new words: synonyms, translations, "successfully". The agent gets them back as `your_words`. The person sees them underlined and accepts such a suggestion on its own; accepting several at once leaves it waiting. A program cannot judge whether such a word is fair, which is why the person does.
- **Entries that differ,** say in their year, are joined only if the person's words settle which is right.
- **A wording of the agent's own has to be named as such** when it talks to the person. It never belongs into `words`.
- **What was shown is what happens.** If the entry has changed since, the suggestion lapses. A later suggestion for the same entry replaces the earlier one. What was declined is not taken again.

After that, the evidence names the agent, as with answers.

## What an agent cannot do

It cannot answer for the person. What it passes to `applire_note_answer` waits in Applire until the person presses "That's right". A wish in `applire_change_document` can change how something is said, not what is claimed. What it suggests with `applire_suggest_correction` waits in the same way. There is no tool to confirm, to accept a suggestion, to delete, or to send an application.

This holds for what comes in through the MCP endpoint. Without a password, any program that runs on your computer can open Applire like your browser does. If your agent may run commands of its own there, set `APPLIRE_PASSWORD`.

The rules an agent should follow arrive with the connection (`GUIDE` in `applire/agent.py`). They help, but nothing depends on an agent obeying them.

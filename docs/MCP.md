# Applire for agents

Applire has an MCP endpoint at `/mcp`. An agent that connects there works for one person.

## Connecting

In Applire: Profile, Agents, "Connect an agent". Give it a name; its notes will carry it. Applire shows a configuration with the address and the key, once. Most agents accept it as it is.

**Claude Code:**

```bash
claude mcp add --transport http applire http://localhost:8484/mcp --header "Authorization: Bearer applire_…"
```

**Agents that can only start programs**, such as Claude Desktop with a local server, use the `applire` command as a bridge. Applire itself has to be running.

```json
{
  "mcpServers": {
    "applire": { "command": "applire", "args": ["mcp"], "env": { "APPLIRE_KEY": "applire_…" } }
  }
}
```

With the app for Mac or Windows, the command is the program inside it: `/Applications/Applire.app/Contents/MacOS/Applire`, or on Windows `%LOCALAPPDATA%\Programs\Applire\Applire.exe`, written out in full.

If Applire runs elsewhere, add `"APPLIRE_URL": "https://jobs.example.org"`. Services that insist on OAuth instead of a key in a header cannot connect yet.

## The tools

| Tool | What it does |
| --- | --- |
| `applire_overview` | the person's career and all applications |
| `applire_add_job` | starts an application from a link or the text of an ad |
| `applire_read_application` | what the ad asks for, what is shown, what is still open |
| `applire_note_answer` | passes on what the person said, for them to confirm |
| `applire_write_documents` | writes CV and letter from everything confirmed |
| `applire_read_documents` | both as text, with the evidence for each line if asked |
| `applire_change_document` | changes wording, length or emphasis |
| `applire_download` | a link to the file that works for 15 minutes |
| `applire_set_status` | sent, interview, offer, closed |

## What an agent cannot do

It cannot answer for the person. What it passes to `applire_note_answer` waits in Applire until the person presses "That's right". A wish in `applire_change_document` can change how something is said, not what is claimed. There is no tool to confirm, to delete, or to send an application.

The rules an agent should follow arrive with the connection (`GUIDE` in `applire/agent.py`). They help, but nothing depends on an agent obeying them.

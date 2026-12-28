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

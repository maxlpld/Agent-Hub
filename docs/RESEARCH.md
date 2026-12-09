# Research sources: Zotero and Consensus

Settings › **Research sources** connects your Zotero library and your Consensus account. The research crew (Scout,
Reader, Synthesist, Critic) and every agent then search them first, before the web, and cite exactly.

## How the agents reach them

| Agent | How |
|---|---|
| Claude Code | The `mona-research` MCP server, given with each turn (its read-only tools need no approval) |
| Codex | The same server, passed with `-c mcp_servers.mona-research…` for each run (Codex' own config is not changed) |
| Pi and any agent with a shell | `python -m agent_hub.research search "<words>"`, `item <KEY>`, `fulltext <KEY>`, `consensus "<question>"` (JSON on stdout) |
| You | `/zotero <words>` and `/consensus <question>` in a chat: Mona runs the search and shows the result |

`/research <question>` sends the question to the research crew; with **Research automatically** on, a message that
asks for papers or sources gets the crew without the command.

## Zotero

Read-only: nothing in Zotero is changed.

* **Automatic** — asks the Zotero app when it answers, else reads its database file. Nothing to set up on a desktop.
* **The database file** — `zotero.sqlite` in the Zotero data folder (found automatically, or choose it). Works with
  every Zotero version, running or not.
* **The Zotero app** — Zotero 7 or later, with *Allow other applications on this computer to communicate with
  Zotero* (Zotero › Settings › Advanced).
* **zotero.org with an API key** — the way to use when Mona runs on a server: on zotero.org, Settings › Security ›
  *Create new private key* (read access is enough); the Library ID is the number shown there as "Your user ID".
  The key is kept in the system keyring, or in the encrypted file of the server.

## Consensus

*Sign in to Consensus* opens consensus.app in your browser (OAuth with PKCE; your password is typed on consensus.app
only). Consensus then sends the browser back to Mona's own address, so it also works from a phone or a PC when Mona
runs on a server. If the browser ends on an error page instead, copy its address and paste it under *Finish the
sign-in*. Mona keeps a search-only sign-in in the keyring (or the encrypted server file). An API key from your
organisation can be used instead.

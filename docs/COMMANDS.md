# Chat commands

Type `/` at the start of a message: the message box lists the commands, and **Settings › Commands** shows them all.
The engine reads them, so they work the same in the desktop app, on the phone and inside a host app.

| Command | What it does |
|---|---|
| `/claude <message>` | Send this message to Claude Code (like `@claude`). |
| `/codex <message>` | Send this message to Codex (ChatGPT). |
| `/local <message>` | Send this message to a local model on this computer. |
| `/research <question>` | The Searcher, Reader, Synthesist and Reviewer agents answer: your Zotero library and Consensus first, then the web, with exact citations. |
| `/zotero <words>` | Search your Zotero library and show the matches (no model, no tokens). |
| `/consensus <question>` | Search peer-reviewed papers with Consensus and show the result (no model). |
| `/note <text>` | Save the text as a new note (linked to the chat). |
| `/todo <task>` | Add the task to your to-do list. |
| `/new` | Start a new chat. |
| `/brainstorm` | Turn brainstorming (ideas only, nothing is run) on or off for this chat. |
| `/help` | Show every command (Settings › Commands). |

`@claude`, `@codex` and `@local` anywhere in a message send it to that AI; `@reviewer`, `@searcher` … (any agent of
the Agents page) ask that agent for that message only. The model receives the message without
the command; the chat shows it as you typed it.

## You choose the model (0.24)

Mona never chooses a model by itself: there is no Auto, no routing profile and no Pi any more. Each chat uses the
model shown in its message box — Claude Code, Codex, an API account or a local model — with, for Claude Code and
Codex, its **version** (Opus, Sonnet, Haiku, or any model name you type) and its **effort** (low … max; *Default* keeps
the model's own). New chats start with the choices of Settings › Models & usage. A chat from before 0.24 that was on
Auto or Pi uses that default model.

## Agents

The **Agents** button next to the model picks the specialists that work on the request (Searcher, Reader, Writer,
Synthesist, Reviewer, Planner, Coder and your own). None picked means all of them: the model decides which ones help,
and may use several — in order, or as parallel sub-agents when it can run them. `@name` in a message asks one agent
for that message only. Agents are made, changed and imported on the **Agents** page (sidebar).

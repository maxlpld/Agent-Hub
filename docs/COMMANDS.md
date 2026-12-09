# Chat commands

Type `/` at the start of a message: the message box lists the commands, and **Settings › Commands** shows them all.
The engine reads them, so they work the same in the desktop app, on the phone and inside a host app.

| Command | What it does |
|---|---|
| `/claude <message>` | Send this message to Claude Code (like `@claude`). |
| `/codex <message>` | Send this message to Codex (ChatGPT). |
| `/pi <message>` | Send this message to Pi; Pi's router picks the model. |
| `/local <message>` | Send this message to a local model on this computer. |
| `/auto <message>` | Let Mona choose the agent for this message, even if the chat has a fixed model. |
| `/quick <message>` | Auto with the quick setting: a small model and few tokens. |
| `/deep <message>` | Auto with the strongest setting, for hard problems. |
| `/research <question>` | The research crew answers: your Zotero library and Consensus first, then the web, with exact citations. |
| `/zotero <words>` | Search your Zotero library and show the matches (no model, no tokens). |
| `/consensus <question>` | Search peer-reviewed papers with Consensus and show the result (no model). |
| `/note <text>` | Save the text as a new note (linked to the chat). |
| `/todo <task>` | Add the task to your to-do list. |
| `/new` | Start a new chat. |
| `/brainstorm` | Turn brainstorming (ideas only, nothing is run) on or off for this chat. |
| `/profile eco \| balanced \| performance \| local \| manual` | Change the routing profile used on Auto. |
| `/help` | Show every command (Settings › Commands). |

`@claude`, `@codex`, `@pi` and `@local` anywhere in a message still work. The model receives the message without
the command; the chat shows it as you typed it.

## Auto, and who decides

* **Auto** (the default): Mona picks Claude Code, Codex or Pi for each message and a strength by the size of the
  request. A short question gets the quick setting (Claude Code: `haiku`; Codex: low reasoning effort); a
  development task gets the strongest. The line under each reply says what was chosen, for example
  `short request → Claude Code · quick · haiku`.
* **Auto decides: Pi** (Settings › Routing): every Auto message goes to Pi, and Pi's own router picks among the
  accounts signed in to Pi. Use this when Pi's router is how you want to work.
* The **routing profile** (Eco · Balanced · Performance · Local only · Manual) is chosen at the top of the model
  picker in the message box, or with `/profile`.

## Pi's router

Settings › Agents › *Pi's router* reads `pi-shift-router.json` in Pi's agent folder (`$PI_CODING_AGENT_DIR`, else
`~/.pi/agent`), lists what is wrong with it (a judge that points to a local model that is not running makes every
message wait, and the reply can stay empty; models that Pi does not list; providers that are not signed in) and
proposes a setup built from the accounts signed in to Pi and the models it lists. Nothing is written until you click
*Use this setup*; the previous file is kept next to it as `pi-shift-router.json.bak-<date>`.

When a Pi turn ends without any text, the chat now says why (for example that the judge could not be reached) instead
of staying empty.

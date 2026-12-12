# Mona

<img src="docs/mona-wordmark.svg" alt="Mona" height="56">

Mona is your AI assistant on your own engine, with a black cat as its mascot (technical name: Agent Hub — the
`agent-hub` command and package).

Your AI agents on your own engine: Claude Code, Codex, Pi, cloud APIs and local models, with chats and projects,
several agents at the same time, approval cards, economical brainstorming, skills, a git worktree per chat, voice
input, honest usage figures, a calendar, a to-do list and e-mail where nothing is ever sent without your click.
One interface everywhere: the Mona app, a browser, the iPhone (installable web app) and SPM Studio's docked
panel. Linux, macOS, Windows.

## The look

Quiet, black and white, with Mona the cat. The colours of the Mona theme (Settings › Personalisation also has
Mona Night and every SPM Studio theme):

| | Mona | Mona Night |
|---|---|---|
| Background | `#FFFFFF` | `#0E0E0E` |
| Surfaces, buttons, chips | `#F5F4F2` | `#1E1E1D` |
| Text and the accent | `#141414` | `#F5F4F2` |
| Secondary text | `#5F5E5A` | `#A3A19C` |
| Lines | `#E9E7E3` | `#2A2A28` |

Usage is shown as the fish (Claude), the kibble bowl (ChatGPT) and the yarn (other cloud accounts), each emptying
as its limit is used; the cat thinks while Mona prepares a reply. The logo, icons and mascot come from the Mona brand
board (`src/agent_hub/web/src/img/`).

## Three ways to use it

![The three modes side by side](docs/img/modes.svg)

1. **Cloud only (no agents)** — chat with a cloud API or a local model. Simple setup, no agents or file tools.
2. **This computer** — the full setup on your PC: Pi, Claude Code and Codex, cloud and local models, routing,
   approvals, skills, worktrees.
3. **My server** — exactly the same, with the engine on your home server or a VPS; your PC and your iPhone are
   its devices.

## Server mode

![How the server setup fits together](docs/img/server-overview.svg)

The engine runs on the server: the agents, your chats and your skills live there, and the server talks to the
cloud AIs with your own accounts. Closing your PC changes nothing: runs continue on the server, and you can follow
them and approve from the iPhone. Nothing is exposed to the internet: the engine listens only on the server itself,
and your devices reach it through Tailscale, a private network that only your own paired devices can join.

Step by step (home server or VPS, Docker or not): [docs/SERVER_MODE.md](docs/SERVER_MODE.md) — the same guide is in
the app (Settings › Mode & server), with a *Test connection* button.

## What it does

| | |
|---|---|
| Chats & projects | New / rename / pin / archive / delete / search / export; projects with a working folder and instructions; new chats proposed to the matching project |
| Files | Attach any file type (PDF with its form fields, ODS / XLSX / CSV, ODT / DOCX, slides, e-mails, archives, images); a card shows each file was received and read; paste a file path, or let the assistant find a file by name |
| Files from the agents | The files an agent makes in a turn are listed under its reply and shown right there: Markdown as a document, code, CSV tables, pictures, PDFs, web pages, audio, video, and the text of Word / Excel / PowerPoint files; one click opens a file beside the chat |
| Code page | A light VS Code: the folder's files, tabs, an editor that indents as you type and wraps long lines, Run (F5) in the folder's `.venv` (found by itself, created with one click), packages, the output and a terminal below, Mona on the right working in the folder — her changes show live in green and red, each one accepted or rejected — [docs/CODE.md](docs/CODE.md) |
| LaTeX | Overleaf-like LaTeX projects on any device: files and outline, completion, a ribbon, Recompile and Auto-compile with the PDF beside the source, logs with one-click package installs, templates, Overleaf link/push/pull — and Mona writing and fixing it with you |
| Presentations | Slides with LaTeX formulas, pictures, GIFs, videos and shapes, themes, speaker notes and a full-screen slide show; export to PDF, PowerPoint and PNG — Mona builds slides with you |
| Linked applications | Programs that work together with Mona (SPM Studio): their folders on the Code page by category, kept in step with your server, and Mona acting in the open application (contract 1.7, [docs/INTEGRATION_CONTRACT.md](docs/INTEGRATION_CONTRACT.md)) |
| Project files | `instructions.md`, playbooks the assistant writes the first time it does a task with you, templates it fills (PDF forms, spreadsheet cells, document placeholders), your private values kept apart; share a project as .zip without the private values |
| Several agents at once | Each chat runs on its own; live status (working, waiting for you, ready, error, queued, interrupted); runs continue when every window is closed and resume after a restart |
| Agents and models | Pi (with its router), Claude Code, Codex, Ollama, LM Studio, llama.cpp, OpenAI / Anthropic / Gemini / OpenRouter / Mistral / DeepSeek API keys, OpenAI-compatible endpoints — [docs/PROVIDERS.md](docs/PROVIDERS.md) |
| Routing | Profiles Eco · Balanced · Performance · Local only · Manual, chosen in the model picker of the message box; on Auto a short request gets a small model (Haiku, low effort) and a development task the strongest; Auto can also hand every message to Pi's router; per-account concurrency; busy model → ask / switch / queue |
| Pi's router | Settings › Agents checks Pi's router setup (a judge that is not running, models Pi does not list) and proposes one built from the accounts signed in to Pi; nothing changes until you click *Use this setup*, and the old file is kept |
| Commands | Type `/` in the message box: `/claude`, `/codex`, `/pi`, `/local`, `/auto`, `/quick`, `/deep`, `/research`, `/zotero`, `/consensus`, `/note`, `/todo`, `/new`, `/brainstorm`, `/profile`, `/help`; all listed in Settings › Commands — [docs/COMMANDS.md](docs/COMMANDS.md) |
| Research sources | Your Zotero library (database file, the Zotero app, or zotero.org for a server) and Consensus (your own account, signed in from any device) for the research crew: the agents search them first and cite exactly — [docs/RESEARCH.md](docs/RESEARCH.md) |
| Approvals | Allowed folders or full access; otherwise Allow / Always allow / Deny cards, answerable from any paired device. Anything that would leave on your behalf (e-mail, push, upload, post) always asks, also with full access |
| Worktrees | A chat that changes a git repository works in its own worktree and branch; *Review changes* shows the diff and the local CI result; Merge only when green, or Open PR / Keep working / Discard |
| Skills | One library in the open Agent Skills format for Claude Code, Codex and Pi (and matching instructions for chat models); add from a folder, a .zip / .skill file, a GitHub URL or by asking in a chat — always after an approval card that lists the files, pinned to the approved content |
| Brainstorming | Economical model, execution blocked by the engine, running specification, budget, *Generate final prompt*, *Start execution* |
| Voice | Hold F11 or press the microphone, also on the iPhone; offline (Vosk, en / fr / de) or a cloud service you allowed |
| Usage | One ring per cloud account (Claude, ChatGPT, API keys; Pi has none, its use counts in the account it used): share of the limit window and reset time only as reported by the provider, otherwise "not reported yet" with the reason and a Refresh button |
| Calendar | Day / week / month / schedule, several calendars, recurrence, reminders (also as iPhone notifications), .ics, subscriptions, Google / Microsoft / iCloud sync |
| To-do | Lists, tags, priority, deadlines, subtasks, smart views, quick add in plain language; dated tasks in the calendar |
| E-mail | IMAP / SMTP or OAuth; the assistant reads and drafts; **every message waits in the outbox for your Send click** — [docs/EMAIL_CALENDAR_OAUTH.md](docs/EMAIL_CALENDAR_OAUTH.md) |
| Purrview | Every morning a short newspaper of new papers chosen for your interests: ranked on your own computer, presented clearly without changing what they say (numbers checked against the paper), open access first; ratings and comments teach it; optional printing and a Magic Mirror feed — [docs/NEWSPAPER.md](docs/NEWSPAPER.md) |
| Keyboard | Everything (F1 lists the shortcuts) |

## Install

One command, then the app asks at its first start how to work (your server, cloud AI accounts or local models):

```bash
# PC (Linux, macOS): the app with its icon in the applications menu and on the desktop
curl -fsSL https://github.com/maxlpld/Agent-Hub/releases/latest/download/install-desktop.sh | bash
# Server (Linux with systemd; add "-s -- --docker" after bash for Docker)
curl -fsSL https://github.com/maxlpld/Agent-Hub/releases/latest/download/install.sh | sudo bash
```

iPhone: open your server's address in Safari, Share › Add to Home Screen: Mona gets its icon like an app.
Updates: Settings › Updates, one button, from any device; the update is installed where the engine runs.

Desktop step by step (the app window, with the engine inside):

```bash
pipx install https://github.com/maxlpld/Agent-Hub/releases/download/v0.5.0/agent_hub-0.5.0-py3-none-any.whl
agent-hub install-desktop      # applications-menu entry and icon (Linux)
agent-hub
```

Server: `install.sh` (systemd service, its own user and venv) or `docker-compose.yml`, both on the releases page.
Everything — update, uninstall, rollback, data folders — in [docs/INSTALL.md](docs/INSTALL.md).

## Documentation

* [docs/SERVER_MODE.md](docs/SERVER_MODE.md) — home server or VPS with Tailscale, pairing the PC and the iPhone
* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — engine, devices, events, security, storage, the web stack
* [docs/API.md](docs/API.md) — the engine API (`/api/v1`, WebSocket events)
* [docs/FEATURES.md](docs/FEATURES.md) — every feature and its status in each interface
* [docs/NEWSPAPER.md](docs/NEWSPAPER.md) — Purrview: setup on a server, model and budget, library access,
  printing, the Magic Mirror feed, privacy
* [docs/COMMANDS.md](docs/COMMANDS.md) — the chat commands (`/research`, `/claude`, `/note` …)
* [docs/RESEARCH.md](docs/RESEARCH.md) — Zotero and Consensus for the research agents, on a desktop or a server
* [docs/CODE.md](docs/CODE.md) — the Code page: editing, running, packages, the terminal, reviewing Mona's changes
* [docs/INTEGRATION_CONTRACT.md](docs/INTEGRATION_CONTRACT.md) — how a host embeds Mona (pinned version + hash)
* [docs/PROVIDERS.md](docs/PROVIDERS.md) · [docs/INSTALL.md](docs/INSTALL.md) · [SECURITY.md](SECURITY.md) · [CONTRIBUTING.md](CONTRIBUTING.md)

## Development

```bash
python -m pip install -e ".[test,server]" numpy && python -m playwright install chromium
python tools/build_web.py           # icons, dist/ for the wheel, offline / emoji checks
QT_QPA_PLATFORM=offscreen python -m pytest -q
python tools/privacy_scan.py        # no personal data in the repository (also a pre-push check)
python tools/screenshots.py         # interface screenshots with sample data
python tools/build_dist.py          # wheel, pin file, install.sh, docker-compose.yml, SHA256SUMS.txt
```

MIT licence.

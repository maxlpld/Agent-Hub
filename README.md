# Agent Hub

An independent, general-purpose AI assistant for the desktop (Linux, macOS, Windows): chats and projects,
several agents running at the same time, approval cards, economical brainstorming before execution, voice input,
honest usage figures and local-model monitoring. It runs on its own or inside a host application
(SPM Studio embeds it as a dockable panel).

**Private repository.** `Agent-Hub` is a technical name, not a product brand.

## What it does

| | |
|---|---|
| Chats & projects | New / rename / pin / archive / delete / search / export; projects with working folder, instructions and memory notes; new chats proposed to the matching project |
| Several agents at once | One panel per chat, single / side-by-side / grid layouts, live tab status (working, waiting for you, ready, error, queued) |
| Backends | Pi (your own, or one set up by the host, with its router), Claude Code, Codex, Ollama, LM Studio, llama.cpp, OpenAI / Anthropic / Gemini / OpenRouter / Mistral / DeepSeek API keys, custom OpenAI-compatible endpoints — see [docs/PROVIDERS.md](docs/PROVIDERS.md) |
| Routing | Profiles Eco · Balanced · Performance · Local only · Manual; per-account concurrency (a Pro/Plus subscription runs one long job at a time by default); busy model → ask / switch / queue |
| Permissions | Allowed folders, everywhere, or full access; otherwise Allow / Always allow / Deny cards (Claude Code permission-prompt MCP tool, Pi approval gate, Codex sandbox). Anything that would leave the computer on your behalf always asks, also with full access |
| Brainstorming | Lightbulb button in the message box: economical model, **execution blocked by the engine**, running specification, budget, *Generate final prompt*, *Start execution* after approval |
| Voice | Click the microphone (or hold F11): offline Vosk in English / French / German, optional cloud transcription with consent; text is inserted for editing, never sent automatically |
| Usage | One ring per cloud account in the provider's colour: share of the limit window and reset time as reported by the provider (Claude Code, Codex, API headers), otherwise *not available from provider*; tokens and cost observed in Agent Hub |
| Local monitoring | Tokens/s and time to first token from Ollama, GPU / VRAM / temperature / power (NVIDIA, AMD on Linux), CPU, RAM — measured or absent |
| Calendar | Day / week / month / schedule, drag to create / move / resize, recurrence with exceptions, time zones, reminders, .ics import / export, subscriptions, optional Google / Microsoft / iCloud sync |
| To-do | Lists, tags, priority, deadlines, repeat, subtasks, links, smart views, quick add in plain language; dated tasks appear in the calendar (linked both ways) |
| E-mail | IMAP / SMTP or OAuth with your own client id; the assistant reads and drafts; **every message waits in the outbox for your Send click** — see [docs/EMAIL_CALENDAR_OAUTH.md](docs/EMAIL_CALENDAR_OAUTH.md) |
| Keyboard | Everything (F1 lists the shortcuts) |

## Install (standalone, no SPM Studio needed)

See [docs/INSTALL.md](docs/INSTALL.md). Short version (Linux / macOS):

```bash
python3 -m venv ~/.local/share/agent-hub-venv
~/.local/share/agent-hub-venv/bin/pip install "agent-hub[all] @ file://$PWD/agent_hub-0.2.1-py3-none-any.whl"
~/.local/share/agent-hub-venv/bin/agent-hub
```

## Documentation

* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — engine, views, host contract, storage, single owner
* [docs/INTEGRATION_CONTRACT.md](docs/INTEGRATION_CONTRACT.md) — how a host embeds Agent Hub (pinned version + hash)
* [docs/PROVIDERS.md](docs/PROVIDERS.md) — capability matrix
* [docs/INSTALL.md](docs/INSTALL.md) — install, update, uninstall, rollback
* [docs/SERVER_MODE.md](docs/SERVER_MODE.md) — future remote / iPhone / e-mail design (not implemented)

## Development

CI runs on your computer (GitHub Actions minutes are not used): `python tools/ci_local.py` runs the same steps as
`.github/workflows/ci.yml`; `python tools/install_hooks.py` makes every `git push` run it first and stop when it is red.

```bash
python -m pip install -e ".[test]" numpy
QT_QPA_PLATFORM=offscreen python -m pytest -q
python tools/build_dist.py          # wheel + pin file (version, commit, wheel and tree SHA-256)
```

MIT licence. Author: maxlpld.

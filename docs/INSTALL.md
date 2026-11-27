# Install, update, uninstall, rollback (standalone)

Agent Hub installs into its **own virtual environment**. It never touches an existing Pi, Ollama, Claude Code or
Codex installation, their sign-ins, or `~/.pi`.

## Get the wheel (private)

From a private release of `maxlpld/Agent-Hub` (Releases › `agent_hub-<version>-py3-none-any.whl` and
`agent_hub.pin.json`), with your GitHub account:

```bash
gh release download v0.2.0 -R maxlpld/Agent-Hub -p 'agent_hub-*.whl' -p 'agent_hub.pin.json'
sha256sum agent_hub-*.whl          # compare with wheel_sha256 in agent_hub.pin.json
```

Or build it from a checkout: `python tools/build_dist.py` → `dist/`.

## Install

Linux / macOS:

```bash
python3 -m venv ~/.local/share/agent-hub-venv
~/.local/share/agent-hub-venv/bin/pip install "./agent_hub-0.2.0-py3-none-any.whl[all]"
~/.local/share/agent-hub-venv/bin/agent-hub          # first start: optional welcome wizard
```

Then Settings › Desktop Integration › *Create a launcher* adds “Agent Hub” to the applications menu and the
`agent-hub` command (`~/.local/bin`).

Windows (PowerShell):

```powershell
py -3 -m venv "$env:LOCALAPPDATA\agent-hub-venv"
& "$env:LOCALAPPDATA\agent-hub-venv\Scripts\pip.exe" install ".\agent_hub-0.2.0-py3-none-any.whl[all]"
& "$env:LOCALAPPDATA\agent-hub-venv\Scripts\agent-hub.exe"
```

`[all]` adds offline voice (vosk, numpy), the OS keyring and psutil; omit it for a minimal install.

## Update

```bash
~/.local/share/agent-hub-venv/bin/pip install --force-reinstall "./agent_hub-<new>-py3-none-any.whl[all]"
```

Data (chats, projects, settings) is kept: it lives in the data folder, not in the environment.

## Uninstall

```bash
rm -rf ~/.local/share/agent-hub-venv ~/.local/bin/agent-hub ~/.local/share/applications/agent-hub.desktop
```

Your data stays in `~/.local/share/agent-hub` (macOS `~/Library/Application Support/Agent Hub`, Windows
`%APPDATA%\Agent Hub`); delete it only if you want to remove every chat. API keys are in the system keyring
under `spm-studio-ai`.

## Rollback

Install the previous wheel the same way (`pip install --force-reinstall` of the older file). The store format is
backwards compatible within 0.x (new fields are ignored by older versions). Before a schema change, the data
folder's `backups/` keeps copies of replaced files.

## Data folder

`AGENT_HUB_DATA=/path agent-hub` (or `agent-hub --data /path`) uses another folder (portable install, tests).

# Install, update, uninstall, rollback

Mona installs into its **own environment**. It never touches an existing Ollama, Claude Code or Codex
installation, their sign-ins, or `~/.pi`.

Every release has: `agent_hub-<version>-py3-none-any.whl` (with the built web interface), `install.sh`,
`docker-compose.yml`, `agent_hub.pin.json` (for hosts that vendor it) and `SHA256SUMS.txt`.

## One command

```bash
# PC (Linux, macOS)
curl -fsSL https://github.com/maxlpld/Mona/releases/latest/download/install-desktop.sh | bash
# with your server opened directly:  ... | bash -s -- --server https://<server>.<tailnet>.ts.net
# Server (Linux with systemd)
curl -fsSL https://github.com/maxlpld/Mona/releases/latest/download/install.sh | sudo bash
# Server in Docker (folder /srv/agent-hub, memory and CPU limits from the computer's size)
curl -fsSL https://github.com/maxlpld/Mona/releases/latest/download/install.sh | sudo bash -s -- --docker
```

The desktop installer puts Mona in `~/.local/share/agent-hub-app` with its icon in the applications menu
and on the desktop, then opens it; the first start asks how to work (your server, cloud AI accounts, local models).
The server installer also installs Claude Code and Codex (0.24: and removes the Pi that earlier versions installed), sets up Tailscale Serve when Tailscale is ready and
prints a pairing code. Both download the release's wheel and check it against `SHA256SUMS.txt`. Prefer to read
them first: download them with `curl -fsSLO`, read, then run with `bash`.

iPhone and iPad: open the server's address in Safari, then Share › Add to Home Screen; Mona opens full screen
with its icon.

## Desktop (Linux, macOS, Windows)

With [pipx](https://pipx.pypa.io) (one command, its own environment):

```bash
pipx install "agent-hub[all] @ https://github.com/maxlpld/Mona/releases/download/v0.9.1/agent_hub-0.9.1-py3-none-any.whl"
agent-hub install-desktop          # Linux: applications-menu entry, app icon and a desktop shortcut
agent-hub                          # first start: choose the mode, sign in, add models
```

Without pipx (Linux; Ubuntu also needs `sudo apt install python3-venv libxcb-cursor0`):

```bash
python3 -m venv ~/.local/share/agent-hub-venv
~/.local/share/agent-hub-venv/bin/pip install \
  "agent-hub[all] @ https://github.com/maxlpld/Mona/releases/download/v0.9.1/agent_hub-0.9.1-py3-none-any.whl"
mkdir -p ~/.local/bin && ln -sf ~/.local/share/agent-hub-venv/bin/agent-hub ~/.local/bin/agent-hub
agent-hub install-desktop          # --no-desktop-shortcut: menu entry and icon only
```

Windows (PowerShell):

```powershell
py -3 -m venv "$env:LOCALAPPDATA\agent-hub-venv"
& "$env:LOCALAPPDATA\agent-hub-venv\Scripts\pip.exe" install ".\agent_hub-0.9.1-py3-none-any.whl[all]"
& "$env:LOCALAPPDATA\agent-hub-venv\Scripts\agent-hub.exe"
```

`[all]` adds offline voice (vosk, numpy), the OS keyring and psutil.

**Which window opens.** The app opens the web interface (the same pages as in a browser) by default. When
Settings › Mode & server is set to **My server**, it always opens your server, and asks for a pairing code the first
time. `agent-hub --connect https://<server>.<tailnet>.ts.net` opens a server given by hand, and
`agent-hub --native` the older native interface, which works only on this computer (Settings › General › Interface
makes it the default again).

### Keep running after the window closes

Settings › Mode & server › *Install the service*, or `agent-hub service install` (systemd user service on Linux,
launchd agent on macOS, a log-on task on Windows). The app then connects to that engine.

## Server (home server or VPS)

See [SERVER_MODE.md](SERVER_MODE.md) for every step (Tailscale Serve, firewall, signing in to the agents,
pairing the PC and the iPhone, backups).

```bash
curl -fsSLO https://github.com/maxlpld/Mona/releases/latest/download/install.sh
less install.sh
sudo bash install.sh               # user "agenthub", /opt/agent-hub, systemd service on 127.0.0.1:8765
```

or Docker Compose: `docker compose up -d --build` with the release's `docker-compose.yml` (published on 127.0.0.1
only).

## LaTeX

The installers check whether the computer has LaTeX. When it has none, Mona's own LaTeX engine is installed into its
data folder (about 15 MB, no administrator), so documents and formulas compile at once; `--no-latex` skips this on
the desktop. Later: Settings › Code › LaTeX › **Install LaTeX**, or `agent-hub latex install`. `agent-hub latex
status` says what is there.

## Update

Settings › Updates › Update now (on the engine computer) or Update the server (on a phone or a PC connected to
a server): the release is downloaded, checked against `SHA256SUMS.txt` and installed where the engine runs, then
Mona restarts and the page reloads. Nothing is installed while agents are working. In Docker the update goes
to the container's volume and a newer image always wins; a server installed by an older `install.sh` (whose
environment belongs to root) needs `sudo bash install.sh --update` once. By hand:

* pipx: `pipx install --force <new wheel URL>`; venv: `pip install --force-reinstall "<new wheel>[all]"`.
* Server: `sudo bash install.sh --update`, or with Docker: download the new release's `docker-compose.yml` into
  the same folder and run `docker compose up -d --build` (the image is built on the server with the version written
  in that file, so `docker compose pull` has nothing to fetch). A `compose.override.yaml` next to it is kept.

Data (chats, projects, settings, skills) is kept: it lives in the data folder, not in the environment.

## Uninstall

```bash
pipx uninstall agent-hub          # or: rm -rf ~/.local/share/agent-hub-venv
agent-hub service remove          # if you installed the background service
rm -f ~/.local/share/applications/agent-hub.desktop ~/.local/share/icons/hicolor/scalable/apps/agent-hub.svg
```

Server: `sudo systemctl disable --now agent-hub && sudo rm /etc/systemd/system/agent-hub.service && sudo rm -rf
/opt/agent-hub /usr/local/bin/agent-hub` (the user `agenthub` and its home keep your data until you remove them).

## Data folders

| | Linux | macOS | Windows |
|---|---|---|---|
| Chats, projects, settings, skills, engine state | `~/.local/share/agent-hub` | `~/Library/Application Support/Agent Hub` | `%APPDATA%\Mona` |
| Secrets | system keyring (`spm-studio-ai`, `agent-hub`) — on a server without keyring: `hub/engine/vault.enc` + `vault.key` (owner only) | Keychain | Credential Manager |

`AGENT_HUB_DATA=/path agent-hub` (or `--data /path`) uses another folder (portable install, tests).

## Rollback

Install the previous wheel the same way. The store format is backwards compatible within 0.x (new fields are
ignored by older versions); the engine's own files (`hub/engine/`) are recreated when missing.

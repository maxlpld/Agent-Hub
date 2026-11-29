#!/usr/bin/env bash
# Agent Hub server installer (Linux with systemd). Read it before running it.
#
#   sudo bash install.sh                 # install version @VERSION@
#   sudo bash install.sh --update        # update to the latest release
#   sudo bash install.sh --wheel FILE    # install a wheel you downloaded
#   sudo bash install.sh --port 8765     # another local port
#
# What it does: creates the system user "agenthub" (home /home/agenthub), a virtual environment in
# /opt/agent-hub, and the systemd service "agent-hub" that runs the engine on 127.0.0.1 only, for that user.
# It opens no port and changes no firewall. Remote access: Tailscale Serve (see the server guide).
set -euo pipefail

VERSION="@VERSION@"
REPO="maxlpld/Agent-Hub"
PORT=8765
WHEEL=""
UPDATE=0
SERVICE_USER="agenthub"
PREFIX="/opt/agent-hub"

while [ $# -gt 0 ]; do
  case "$1" in
    --update) UPDATE=1 ;;
    --wheel) WHEEL="$2"; shift ;;
    --port) PORT="$2"; shift ;;
    --version) VERSION="$2"; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

if [ "$(id -u)" -ne 0 ]; then echo "Run with sudo (it creates a user and a system service)." >&2; exit 1; fi
command -v python3 >/dev/null || { echo "python3 (3.10 or newer) is required." >&2; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || { echo "Python 3.10 or newer is required." >&2; exit 1; }
python3 -m venv --help >/dev/null 2>&1 || { echo "python3-venv is required (apt install python3-venv)." >&2; exit 1; }
command -v git >/dev/null || echo "note: git is not installed; agents and worktrees need it (apt install git)."
command -v node >/dev/null || echo "note: Node.js 20+ is not installed; Claude Code, Codex and Pi need it."

if [ "$UPDATE" = 1 ] && [ -z "$WHEEL" ]; then
  latest=$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"].lstrip("v"))')
  VERSION="${latest:-$VERSION}"
fi

if ! id "$SERVICE_USER" >/dev/null 2>&1; then
  useradd --system --create-home --home-dir "/home/$SERVICE_USER" --shell /bin/bash "$SERVICE_USER"
  echo "created user $SERVICE_USER"
fi
sudo -u "$SERVICE_USER" mkdir -p "/home/$SERVICE_USER/github" "/home/$SERVICE_USER/.npm-global"
sudo -u "$SERVICE_USER" bash -c 'command -v npm >/dev/null && npm config set prefix "$HOME/.npm-global" || true'

mkdir -p "$PREFIX"
[ -x "$PREFIX/venv/bin/python" ] || python3 -m venv "$PREFIX/venv"
"$PREFIX/venv/bin/pip" install -q --upgrade pip
if [ -z "$WHEEL" ]; then
  WHEEL="/tmp/agent_hub-$VERSION-py3-none-any.whl"
  curl -fsSL -o "$WHEEL" "https://github.com/$REPO/releases/download/v$VERSION/agent_hub-$VERSION-py3-none-any.whl"
  curl -fsSL -o /tmp/agent-hub-SHA256SUMS.txt "https://github.com/$REPO/releases/download/v$VERSION/SHA256SUMS.txt"
  (cd /tmp && grep " agent_hub-$VERSION-py3-none-any.whl\$" agent-hub-SHA256SUMS.txt | sha256sum -c -) \
    || { echo "checksum mismatch: not installing" >&2; exit 1; }
fi
# the server needs no Qt: the wheel without its desktop dependency, plus what the engine uses
"$PREFIX/venv/bin/pip" install -q --no-deps --force-reinstall "$WHEEL"
"$PREFIX/venv/bin/pip" install -q "cryptography>=41" "segno>=1.5" "keyring>=24"
ln -sf "$PREFIX/venv/bin/agent-hub" /usr/local/bin/agent-hub

cat > /etc/systemd/system/agent-hub.service <<UNIT
[Unit]
Description=Agent Hub engine (127.0.0.1 only; remote access through Tailscale Serve)
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
User=$SERVICE_USER
WorkingDirectory=/home/$SERVICE_USER
Environment=PATH=/home/$SERVICE_USER/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$PREFIX/venv/bin/agent-hub serve --host 127.0.0.1 --port $PORT --tailscale
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now agent-hub.service
systemctl restart agent-hub.service

echo
echo "Agent Hub $VERSION is running on 127.0.0.1:$PORT (user $SERVICE_USER)."
echo "Next steps (see the server guide):"
echo "  1. sign in to the agents:   sudo -iu $SERVICE_USER claude ; sudo -iu $SERVICE_USER codex login ; sudo -iu $SERVICE_USER pi"
echo "  2. Tailscale Serve:         sudo tailscale serve --bg --https=443 http://127.0.0.1:$PORT"
echo "  3. pair your devices:       sudo -iu $SERVICE_USER agent-hub pair --qr"

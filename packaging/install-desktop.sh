#!/usr/bin/env bash
# Agent Hub desktop installer (Linux and macOS, no sudo). One command; read it before running it.
#
#   curl -fsSL https://github.com/maxlpld/Mona/releases/latest/download/install-desktop.sh | bash
#
#   bash install-desktop.sh                       # install version @VERSION@ for this user, with the app icon
#   bash install-desktop.sh --server URL          # and open your Agent Hub server (its https address on your tailnet)
#   bash install-desktop.sh --wheel FILE          # install a wheel you downloaded
#   options: --no-shortcut (no desktop shortcut) · --no-start (do not open the app at the end) ·
#            --no-latex (do not install LaTeX when this computer has none)
#
# What it does: creates ~/.local/share/agent-hub-app/venv with Agent Hub and its desktop parts, links the command
# ~/.local/bin/agent-hub, adds Agent Hub to the applications menu with its icon (and a desktop shortcut), then
# opens it. At the first start the app asks how to work: your own server, cloud AI accounts, or local models.
# LaTeX: when this computer has none, Mona's own LaTeX engine is installed into Mona's data folder (about 15 MB, no
# administrator), so documents and formulas compile out of the box; a LaTeX you already have is used as it is.
# Updates: Settings › Updates › Update now. Nothing is installed system-wide.
set -euo pipefail

VERSION="@VERSION@"
REPO="maxlpld/Mona"
WHEEL=""
SERVER=""
SHORTCUT=1
START=1
LATEX=1
HOME_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/agent-hub-app"
BIN="$HOME/.local/bin"

while [ $# -gt 0 ]; do
  case "$1" in
    --wheel) WHEEL="$2"; shift ;;
    --server) SERVER="$2"; shift ;;
    --version) VERSION="$2"; shift ;;
    --no-shortcut) SHORTCUT=0 ;;
    --no-start) START=0 ;;
    --no-latex) LATEX=0 ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

if [ "$(id -u)" -eq 0 ]; then echo "Run this as your own user, without sudo." >&2; exit 1; fi
command -v python3 >/dev/null || { echo "python3 (3.10 or newer) is required." >&2; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || { echo "Python 3.10 or newer is required." >&2; exit 1; }
if ! python3 -m venv --help >/dev/null 2>&1 || ! python3 -c 'import ensurepip' 2>/dev/null; then
  echo "The Python venv module is missing. On Debian or Ubuntu:  sudo apt install python3-venv" >&2; exit 1
fi

echo "Installing Mona (Agent Hub) $VERSION for $(id -un)…"
mkdir -p "$HOME_DIR" "$BIN"
[ -x "$HOME_DIR/venv/bin/python" ] || python3 -m venv "$HOME_DIR/venv"
"$HOME_DIR/venv/bin/pip" install -q --upgrade pip
if [ -z "$WHEEL" ]; then
  tmp=$(mktemp -d)
  WHEEL="$tmp/agent_hub-$VERSION-py3-none-any.whl"
  curl -fsSL -o "$WHEEL" "https://github.com/$REPO/releases/download/v$VERSION/agent_hub-$VERSION-py3-none-any.whl"
  curl -fsSL -o "$tmp/SHA256SUMS.txt" "https://github.com/$REPO/releases/download/v$VERSION/SHA256SUMS.txt"
  (cd "$tmp" && grep " agent_hub-$VERSION-py3-none-any.whl\$" SHA256SUMS.txt | shasum -a 256 -c - >/dev/null 2>&1 \
     || grep " agent_hub-$VERSION-py3-none-any.whl\$" SHA256SUMS.txt | sha256sum -c - >/dev/null) \
    || { echo "checksum mismatch: not installing" >&2; exit 1; }
fi
"$HOME_DIR/venv/bin/pip" install -q "${WHEEL}[all]"
ln -sf "$HOME_DIR/venv/bin/agent-hub" "$BIN/agent-hub"

if [ "$SHORTCUT" = 1 ]; then
  "$HOME_DIR/venv/bin/agent-hub" install-desktop || true
else
  "$HOME_DIR/venv/bin/agent-hub" install-desktop --no-desktop-shortcut || true
fi

# 0.22: LaTeX out of the box. With --server the documents compile on the server, which has its own LaTeX.
if [ "$LATEX" = 1 ] && [ -z "$SERVER" ]; then
  if "$HOME_DIR/venv/bin/agent-hub" latex status >/dev/null 2>&1; then
    echo "LaTeX: found on this computer."
  else
    echo "LaTeX: not found on this computer; installing Mona's own LaTeX engine (about 15 MB)…"
    "$HOME_DIR/venv/bin/agent-hub" latex install \
      || echo "note: LaTeX was not installed (no network?). Mona works without it; Settings › Code › LaTeX installs it later."
  fi
fi

echo
echo "Mona $VERSION is installed: open it from the applications menu or the desktop icon."
case ":$PATH:" in *":$BIN:"*) ;; *) echo "(the command is $BIN/agent-hub; add $BIN to your PATH to type just agent-hub)";; esac
echo "Updates: Settings › Updates › Update now."

if [ "$START" = 1 ] && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ] || [ "$(uname)" = Darwin ]; }; then
  if [ -n "$SERVER" ]; then
    nohup "$HOME_DIR/venv/bin/agent-hub" --connect "$SERVER" >/dev/null 2>&1 &
  else
    nohup "$HOME_DIR/venv/bin/agent-hub" >/dev/null 2>&1 &
  fi
fi

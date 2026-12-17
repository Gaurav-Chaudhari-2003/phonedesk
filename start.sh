#!/usr/bin/env bash
# PhoneDesk for Linux and macOS. Run it once:
#
#   ./start.sh
#
# The first time it installs what is missing, sets everything up, starts PhoneDesk (also after every
# login) and shows the link and QR code for your phone. Later it just shows the link again.
#
#   ./start.sh --setup     go through the setup again
#   ./start.sh --here      run PhoneDesk in this terminal instead (Ctrl+C stops it)
#   ./start.sh --help      all other options (they are passed on to server.py)
cd "$(dirname "$0")" || exit 1
OS=$(uname)
DONE=.venv/.setup-done
export PATH="$PWD/tools:$PATH"  # cloudflared, when the setup downloaded it

bold() { printf '\n\033[1m%s\033[0m\n' "$*"; }
yes_no() { # yes_no "Question?" y|n -> true for yes. Without a terminal: the default.
  local hint=" [Y/n] " answer
  [ "$2" = n ] && hint=" [y/N] "
  [ -t 0 ] || { [ "$2" = y ]; return; }
  read -r -p "$1$hint" answer
  [[ ${answer:-$2} =~ ^[Yy] ]]
}
set_env() { # set_env NAME value: in .env, keeping all other lines
  [ -f .env ] || { cp .env.example .env && chmod 600 .env; }
  if grep -q "^$1=" .env; then sed -i.bak "s|^$1=.*|$1=$2|" .env && rm -f .env.bak
  else printf '%s=%s\n' "$1" "$2" >> .env; fi
}

python_cmd() { # a Python 3.10 or newer, or nothing
  local py
  for py in /usr/bin/python3 python3 python3.13 python3.12 python3.11 python3.10; do
    if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
      command -v "$py"; return
    fi
  done
}

# What the system itself has to provide: Python, and on Linux GStreamer for screen, video and sound.
missing_parts() {
  local py; py=$(python_cmd)
  [ -n "$py" ] || { echo python; return; }
  "$py" - "$OS" <<'PY'
import shutil, sys
miss = []
try:
    import ensurepip, venv  # noqa: F401
except ImportError:
    miss.append("venv")
if sys.argv[1] == "Linux":
    try:
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        need = ["pipewiresrc", "glupload", "videoconvert", "appsrc", "appsink", "vp8enc", "vp8dec",
                "pulsesrc", "opusenc", "opusdec", "pipewiresink", "videoscale", "videorate"]
        if any(not Gst.ElementFactory.find(e) for e in need):
            miss.append("gstreamer")
    except Exception:
        miss.append("gstreamer")
    if not shutil.which("notify-send"):
        miss.append("notifications")
print(" ".join(miss))
PY
}

install_system_parts() {
  local missing cmd=""
  missing=$(missing_parts)
  [ -z "$missing" ] && return 0
  bold "Missing on this PC: $missing"
  if [ "$OS" = Darwin ]; then
    if command -v brew >/dev/null; then cmd="brew install python@3.12"
    else echo "Install Python 3.10 or newer from https://www.python.org/downloads/ and run ./start.sh again."; exit 1; fi
  elif command -v apt-get >/dev/null; then
    cmd="sudo apt-get install -y python3 python3-venv python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-gl libnotify-bin"
  elif command -v dnf >/dev/null; then
    cmd="sudo dnf install -y python3 python3-gobject gstreamer1-plugins-base gstreamer1-plugins-good pipewire-gstreamer libnotify"
  elif command -v pacman >/dev/null; then
    cmd="sudo pacman -S --needed --noconfirm python python-gobject gst-plugins-base gst-plugins-good gst-plugin-pipewire libnotify"
  elif command -v zypper >/dev/null; then
    cmd="sudo zypper install -y python3 python3-gobject typelib-1_0-Gst-1_0 gstreamer-plugins-base gstreamer-plugins-good gstreamer-plugin-pipewire libnotify-tools"
  else
    echo "Install with your package manager: Python 3.10+ with venv, python3-gobject, GStreamer (base, good, gl, pipewire)."
    exit 1
  fi
  echo "This command installs them (it may ask for your password):"
  echo "  $cmd"
  if yes_no "Install now?" y; then
    [[ $cmd == *apt-get* ]] && sudo apt-get update -qq
    $cmd || { echo "[!] Installing failed. Fix the problem above and run ./start.sh again."; exit 1; }
  fi
  missing=$(missing_parts)
  if [[ " $missing " == *" python "* || " $missing " == *" venv "* ]]; then
    echo "[!] Python 3.10 or newer (with venv) is still missing."; exit 1
  fi
  [ -n "$missing" ] && echo "[!] Still missing: $missing. PhoneDesk runs, but some features stay off."
  return 0
}

make_venv() {
  [ -x .venv/bin/python ] && return
  local py; py=$(python_cmd)
  [ -n "$py" ] || { echo "[!] Python 3.10 or newer is needed. Run ./start.sh in a terminal to install it."; exit 1; }
  echo "Setting up PhoneDesk's own Python packages…"
  # Linux: the venv must see the system's python3-gi, which the screen capture needs
  if [ "$OS" = Linux ]; then "$py" -m venv --system-site-packages .venv; else "$py" -m venv .venv; fi \
    || { rm -rf .venv; echo "[!] Could not make the Python environment"; exit 1; }
}

update_packages() { # new packages after an update. Without network PhoneDesk still starts with the old ones.
  if [ "$OS" = Linux ] && [ -f .venv/pyvenv.cfg ]; then
    sed -i 's/^include-system-site-packages = false/include-system-site-packages = true/' .venv/pyvenv.cfg
  fi
  if ! cmp -s requirements.txt .venv/requirements.txt; then
    .venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt \
      && cp requirements.txt .venv/requirements.txt
  fi
}

get_cloudflared() { # into ./tools: no changes to the system
  local arch
  if [ "$OS" = Darwin ]; then command -v brew >/dev/null && brew install cloudflared; return; fi
  case "$(uname -m)" in
    x86_64|amd64) arch=amd64 ;; aarch64|arm64) arch=arm64 ;; armv7l|armv6l) arch=arm ;; *) return 1 ;;
  esac
  mkdir -p tools && echo "Downloading cloudflared…" \
    && curl -fL --progress-bar -o tools/cloudflared.part \
         "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$arch" \
    && chmod +x tools/cloudflared.part && mv tools/cloudflared.part tools/cloudflared
}

setup_remote() {
  bold "Use PhoneDesk from anywhere (mobile data, any Wi-Fi)?"
  echo "You get an https link that works on every network. Your access key and the approval of each"
  echo "new phone still protect it."
  if ! yes_no "Turn it on?" y; then set_env PHONEDESK_REMOTE false; return; fi
  if ! command -v cloudflared >/dev/null && ! command -v tailscale >/dev/null; then
    get_cloudflared || echo "[!] Could not get cloudflared. Install it or Tailscale, then run ./start.sh --setup"
  fi
  set_env PHONEDESK_REMOTE true
  if ! command -v tailscale >/dev/null; then
    echo "Tip: with Tailscale (free: https://tailscale.com/download) the link never changes. Without it,"
    echo "the link changes when PhoneDesk restarts; ./start.sh always shows the current one."
  fi
}

can_autostart() {
  [ "$OS" = Darwin ] || { command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; }
}

running() { # is PhoneDesk answering on its port?
  [ -x .venv/bin/python ] && .venv/bin/python - <<'PY'
import socket, sys
from pathlib import Path
port, env = 8765, Path(".env")
for line in env.read_text(encoding="utf-8-sig").splitlines() if env.exists() else []:
    name, _, value = line.strip().partition("=")
    if name == "PHONEDESK_PORT" and value.strip().isdigit():
        port = int(value)
with socket.socket() as s:
    s.settimeout(1)
    sys.exit(s.connect_ex(("127.0.0.1", port)) != 0)
PY
}

show_links() { .venv/bin/python server.py 2>/dev/null; }

wait_and_show() { # PhoneDesk starts in the background: wait for it, then show the links
  printf 'Starting'
  for _ in $(seq 40); do running && break; printf '.'; sleep 0.5; done
  if grep -q '^PHONEDESK_REMOTE=true' .env 2>/dev/null && ! command -v tailscale >/dev/null; then
    for _ in $(seq 60); do [ -f .public_url ] && break; printf '.'; sleep 1; done  # the tunnel needs a moment
  fi
  echo
  show_links
}

# ------------------------------------------------------------------------------------------- main
HERE=0 SETUP=0 ARGS=()
for a in "$@"; do
  case "$a" in --here) HERE=1 ;; --setup) SETUP=1 ;; *) ARGS+=("$a") ;; esac
done

# Started by the system (autostart), without a terminal, or with options: just run.
if [ -n "${INVOCATION_ID:-}${XPC_SERVICE_NAME:-}" ] || [ ! -t 0 ] || [ ${#ARGS[@]} -gt 0 ]; then
  make_venv
  update_packages
  exec .venv/bin/python server.py "${ARGS[@]}"
fi

[ -x .venv/bin/python ] && [ -f .env ] && [ ! -f "$DONE" ] && touch "$DONE"  # set up by an older version

if [ "$SETUP" = 1 ] || [ ! -f "$DONE" ]; then
  bold "PhoneDesk setup"
  install_system_parts
  make_venv
  update_packages
  [ -f .env ] || { cp .env.example .env && chmod 600 .env; }
  setup_remote
  touch "$DONE"
  if [ "$HERE" = 0 ] && can_autostart; then
    bold "Start PhoneDesk by itself after every login?"
    if yes_no "Keep it running in the background" y; then
      [ "$OS" = Linux ] && echo "If the PC now shows a 'Remote Desktop' dialog: pick the screen, turn on" \
        "'Allow Remote Interaction' and press Share. This is needed only once."
      ./autostart.sh install >/dev/null && wait_and_show
      bold "Done! Open the link on your phone or scan the QR code. The PC asks once to allow the phone."
      echo "Run ./start.sh any time to see the link again."
      exit 0
    fi
  fi
fi

update_packages
if [ "$HERE" = 0 ] && running; then
  show_links
  exit 0
fi
exec .venv/bin/python server.py "${ARGS[@]}"

#!/usr/bin/env bash
# Linux: start PhoneDesk by itself after every login, and again whenever it stops unexpectedly.
#   ./autostart.sh install | remove | status | restart | logs
# Options such as "any network" come from .env (PHONEDESK_REMOTE=true).
cd "$(dirname "$0")" || exit 1
NAME=phonedesk.service
UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$NAME"

if ! systemctl --user show-environment >/dev/null 2>&1; then
  echo "[!] This needs Linux with systemd. Run it as your own user, without sudo."
  exit 1
fi

case "$1" in
  install)
    mkdir -p "$(dirname "$UNIT")"
    DIR=$(pwd | sed 's/%/%%/g')
    cat > "$UNIT" <<UNIT
[Unit]
Description=PhoneDesk: control this PC from a phone
PartOf=graphical-session.target
After=graphical-session.target
StartLimitIntervalSec=0

[Service]
ExecStart="$DIR/start.sh"
Environment=PYTHONUNBUFFERED=1
Restart=always
RestartSec=5
TimeoutStopSec=10

[Install]
WantedBy=graphical-session.target
UNIT
    systemctl --user daemon-reload && systemctl --user enable "$NAME" && systemctl --user restart "$NAME" || exit 1
    echo "PhoneDesk is running and starts after every login."
    echo "For your link and QR code run: ./start.sh"
    ;;
  remove)
    systemctl --user disable --now "$NAME"
    rm -f "$UNIT"
    systemctl --user daemon-reload
    echo "PhoneDesk no longer starts by itself."
    ;;
  status|restart) systemctl --user --no-pager "$1" "$NAME" ;;
  logs) journalctl --user -u "$NAME" -n 50 --no-pager ;;
  *) echo "Usage: ./autostart.sh install | remove | status | restart | logs"; exit 1 ;;
esac

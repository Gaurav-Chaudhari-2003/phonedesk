#!/usr/bin/env bash
# Start PhoneDesk by itself after every login, and again whenever it stops unexpectedly.
#   ./autostart.sh install | remove | status | restart | logs
# ./start.sh does "install" for you during the setup. Options such as "any network" come from .env.
cd "$(dirname "$0")" || exit 1

if [ "$(uname)" = Darwin ]; then  # macOS: a LaunchAgent
  LABEL=io.github.phonedesk
  PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
  case "$1" in
    install)
      mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
      cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$PWD/start.sh</string></array>
  <key>WorkingDirectory</key><string>$PWD</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>EnvironmentVariables</key><dict><key>PYTHONUNBUFFERED</key><string>1</string></dict>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/PhoneDesk.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/PhoneDesk.log</string>
</dict></plist>
PLIST
      launchctl unload "$PLIST" 2>/dev/null
      launchctl load -w "$PLIST" || exit 1
      echo "PhoneDesk is running and starts after every login. For your link run: ./start.sh"
      ;;
    remove) launchctl unload -w "$PLIST" 2>/dev/null; rm -f "$PLIST"; echo "PhoneDesk no longer starts by itself." ;;
    status) launchctl list | grep "$LABEL" || echo "not running" ;;
    restart) launchctl kickstart -k "gui/$(id -u)/$LABEL" ;;
    logs) tail -n 50 "$HOME/Library/Logs/PhoneDesk.log" ;;
    *) echo "Usage: ./autostart.sh install | remove | status | restart | logs"; exit 1 ;;
  esac
  exit
fi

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

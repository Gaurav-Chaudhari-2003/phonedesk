#!/usr/bin/env bash
# macOS / Linux launcher.  ./start.sh = same Wi-Fi,  ./start.sh --remote = any network
cd "$(dirname "$0")"
PY=python3
[ -x /usr/bin/python3 ] && [ "$(uname)" = Linux ] && PY=/usr/bin/python3
# Linux: the venv must see the system's python3-gi, which Wayland capture needs
if [ "$(uname)" = Linux ] && [ -d .venv ]; then
  sed -i 's/^include-system-site-packages = false/include-system-site-packages = true/' .venv/pyvenv.cfg
fi
if [ ! -d .venv ]; then
  echo "First run: setting up..."
  if [ "$(uname)" = Linux ]; then "$PY" -m venv --system-site-packages .venv; else "$PY" -m venv .venv; fi \
    && .venv/bin/pip install -q -r requirements.txt || { rm -rf .venv; exit 1; }
fi
# after an update: new packages. Without network PhoneDesk still starts with the old ones.
if ! cmp -s requirements.txt .venv/requirements.txt; then
  .venv/bin/pip install -q -r requirements.txt && cp requirements.txt .venv/requirements.txt
fi
exec .venv/bin/python server.py "$@"

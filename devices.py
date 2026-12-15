"""Which phones may connect. The link alone is not enough: a new phone also has to be allowed once,
on the PC or on a phone that is already allowed.

Every phone browser makes up its own random secret; devices.json keeps only a hash of it.
"""
import hashlib
import html
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

ALLOWED, PENDING, BLOCKED = "allowed", "pending", "blocked"
WAIT = 180  # seconds a request stays open
MAX_PENDING = 3  # open requests at the same time
MAX_PER_HOUR = 12  # requests, so that a leaked link cannot flood the PC with questions
FIELDS = {"id", "hash", "name", "status", "code", "added", "seen", "ip"}


class Devices:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.items = []
        self.seen = None  # the file's content when we last read it; None = there is no file
        self.asked = deque()
        self.load()

    def load(self):
        """Reads the file again when the command line (or the user) changed it. Compares the content:
        the time stamp of a file can stay the same over quick changes (Windows)."""
        with self.lock:
            try:
                raw = self.path.read_bytes()
            except FileNotFoundError:
                self.items, self.seen = [], None
                return
            if raw != self.seen:
                self.items = [d for d in json.loads(raw.decode("utf-8")) if FIELDS <= d.keys()]
                self.seen = raw

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        raw = json.dumps(self.items, indent=1, ensure_ascii=False).encode("utf-8")
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        os.replace(tmp, self.path)
        self.seen = raw

    def find(self, dev_id):
        with self.lock:
            self.load()
            return next((d for d in self.items if d["id"] == dev_id), None)

    def status(self, dev_id):
        dev = self.find(dev_id)
        return dev["status"] if dev else None

    def allowed(self, secret):
        """The entry of an allowed phone, or None."""
        dev = self.find(self._hash(secret)[:10]) if secret else None
        ok = dev and dev["status"] == ALLOWED and secrets.compare_digest(dev["hash"], self._hash(secret))
        return dev if ok else None

    @staticmethod
    def _hash(secret):
        return hashlib.sha256(str(secret).encode()).hexdigest()

    def knock(self, secret, name, ip):
        """A phone with the right key connects. Returns its entry, or None when it must go away.

        The very first phone is allowed without asking: right after the setup that is the owner, and
        there is no other phone yet that could answer."""
        now = int(time.time())
        name = "".join(c for c in str(name) if c.isprintable())[:60] or "Unknown phone"
        with self.lock:
            self.load()
            self.items = [d for d in self.items if d["status"] != PENDING or now - d["added"] < WAIT]
            full = self._hash(secret)
            dev = next((d for d in self.items if d["hash"] == full), None)
            if dev is None:
                first = self.seen is None  # no devices.json yet
                if not first:
                    while self.asked and now - self.asked[0] > 3600:
                        self.asked.popleft()
                    waiting = sum(d["status"] == PENDING for d in self.items)
                    if waiting >= MAX_PENDING or len(self.asked) >= MAX_PER_HOUR:
                        return None
                    self.asked.append(now)
                dev = {"id": full[:10], "hash": full, "status": ALLOWED if first else PENDING,
                       "code": f"{secrets.randbelow(10000):04d}", "added": now}
                self.items.append(dev)
            elif dev["status"] == BLOCKED:
                return None
            dev.update(name=name, ip=ip, seen=now)
            self.save()
            return dict(dev)

    def set(self, dev_id, status):
        with self.lock:
            dev = self.find(dev_id)
            if dev:
                dev["status"] = status
                self.save()
            return dev

    def remove(self, dev_id):
        with self.lock:
            self.load()
            self.items = [d for d in self.items if d["id"] != dev_id]
            self.save()

    def listing(self):
        with self.lock:
            self.load()
            keys = ("id", "name", "status", "code", "seen", "ip")
            return [{k: d[k] for k in keys} for d in self.items]


class Question:
    """Asks on the PC whether a new phone may connect; answer(True/False) is called from a thread."""

    def __init__(self, dev, answer):
        self.proc = None
        self.text = (f"{dev['name']} ({dev['ip']}) wants to see and control this PC.\n"
                     f"Allow it only if the phone shows the code {dev['code']}.")
        threading.Thread(target=self._ask, args=(answer,), daemon=True).start()

    def _ask(self, answer):
        title = "PhoneDesk: allow a new phone?"
        try:
            if sys.platform.startswith("win"):
                import ctypes
                flags = 0x4 | 0x30 | 0x100 | 0x1000  # yes/no, warning, default "no", on top
                answer(ctypes.windll.user32.MessageBoxW(None, self.text, title, flags) == 6)
                return
            if sys.platform == "darwin":
                quoted = json.dumps(self.text, ensure_ascii=False)
                cmd = ["osascript", "-e", f'display dialog {quoted} with title "{title}" buttons '
                       f'{{"Deny", "Allow"}} default button "Deny" giving up after {WAIT}']
            else:
                cmd = ["notify-send", "--app-name=PhoneDesk", "--urgency=critical", "--icon=phone",
                       "--action=allow=Allow", "--action=deny=Deny", title, html.escape(self.text)]
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            out = self.proc.communicate()[0].lower()
            if "allow" in out:
                answer(True)
            elif "deny" in out:
                answer(False)
        except OSError:
            pass  # no notifications here: the command line and other phones can still answer

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)  # makes notify-send take its notification back


def notify(text):
    """A plain notification on the PC, where that is possible."""
    if sys.platform.startswith("linux"):
        cmd = ["notify-send", "--app-name=PhoneDesk", "--icon=phone", "PhoneDesk", html.escape(text)]
    elif sys.platform == "darwin":
        cmd = ["osascript", "-e",
               f'display notification {json.dumps(text, ensure_ascii=False)} with title "PhoneDesk"']
    else:
        return
    def show():
        try:  # run() waits for it, so no finished process is left behind
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        except (OSError, subprocess.SubprocessError):
            pass
    threading.Thread(target=show, daemon=True).start()

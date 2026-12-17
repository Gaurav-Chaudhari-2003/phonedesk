"""One-tap things on the PC: how it is doing, power, starting apps, and the user's own buttons."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None

LINUX, MAC, WINDOWS = sys.platform.startswith("linux"), sys.platform == "darwin", sys.platform.startswith("win")


_last = {}  # previous counters, to turn totals into speeds


def _rates(now):
    """Network and disk speed since the previous call (bytes and packets a second)."""
    nics = psutil.net_io_counters(pernic=True)
    net = [c for name, c in nics.items() if not name.startswith(("lo", "Loopback"))]
    disk = psutil.disk_io_counters()
    cur = {"netDown": sum(c.bytes_recv for c in net), "netUp": sum(c.bytes_sent for c in net),
           "pktIn": sum(c.packets_recv for c in net), "pktOut": sum(c.packets_sent for c in net),
           "diskRead": disk.read_bytes if disk else 0, "diskWrite": disk.write_bytes if disk else 0}
    if "cur" in _last and now - _last["at"] < 0.5:  # two phones ask at once: same answer
        return _last.get("rates", {})
    if "cur" in _last:
        took = now - _last["at"]
        _last["rates"] = {k: max(0, round((v - _last["cur"][k]) / took)) for k, v in cur.items()}
    _last.update(at=now, cur=cur)
    return _last.get("rates", {})


def status():
    if not psutil:
        return {}
    mem, disk = psutil.virtual_memory(), psutil.disk_usage(str(Path.home()))
    out = {"cpu": psutil.cpu_percent(), "mem": mem.percent, "memUsed": mem.total - mem.available,
           "memTotal": mem.total, "disk": disk.percent, "diskFree": disk.free,
           "up": int(time.time() - psutil.boot_time())}
    try:
        out.update(_rates(time.monotonic()))
    except Exception:  # noqa: BLE001 - some systems hide these counters
        pass
    battery = getattr(psutil, "sensors_battery", lambda: None)()
    if battery:
        out.update(battery=round(battery.percent), plugged=bool(battery.power_plugged))
    temps = getattr(psutil, "sensors_temperatures", dict)()
    for chip in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
        if temps.get(chip):
            out["temp"] = round(max(t.current for t in temps[chip]))
            break
    return out


POWER = {
    "sleep": ["systemctl", "suspend"] if LINUX else ["pmset", "sleepnow"] if MAC else
             ["rundll32.exe", "powrprof.dll,SetSuspendState", "0", "1", "0"],
    "restart": ["systemctl", "reboot"] if LINUX else
               ["osascript", "-e", 'tell app "System Events" to restart'] if MAC else ["shutdown", "/r", "/t", "3"],
    "shutdown": ["systemctl", "poweroff"] if LINUX else
                ["osascript", "-e", 'tell app "System Events" to shut down'] if MAC else ["shutdown", "/s", "/t", "3"],
}


def start(cmd):
    """Starts a program that keeps running when PhoneDesk stops. Returns an error text or None."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PHONEDESK_")}
    if LINUX and shutil.which("systemd-run"):  # else systemd stops it together with our service
        cmd = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", *cmd]
    with tempfile.TemporaryFile() as err:
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                                    cwd=Path.home(), env=env, start_new_session=True)
            code = proc.wait(2)
        except subprocess.TimeoutExpired:
            return None  # still running: that is what we want
        except OSError as exc:
            return str(exc)
        if code:
            err.seek(0)
            lines = err.read().decode(errors="replace").strip().splitlines()
            return lines[-1][:300] if lines else f"ended with code {code}"
    return None


def power(what):
    return start(POWER[what]) if what in POWER else "unknown"


def apps():
    """Installed programs as {id: name}."""
    found = {}
    if LINUX:
        try:
            from gi.repository import Gio
        except ImportError:
            return {}
        for app in Gio.AppInfo.get_all():
            if app.should_show() and hasattr(app, "get_filename") and app.get_filename():
                found[app.get_filename()] = app.get_display_name()
    elif MAC:
        for folder in ("/Applications", "/System/Applications", str(Path.home() / "Applications")):
            found.update((str(p), p.stem) for p in Path(folder).glob("*.app"))
    else:
        for var in ("PROGRAMDATA", "APPDATA"):
            menu = Path(os.environ.get(var, "")) / "Microsoft/Windows/Start Menu/Programs"
            found.update((str(p), p.stem) for p in menu.rglob("*.lnk") if "uninstall" not in p.stem.lower())
    return dict(sorted(found.items(), key=lambda item: item[1].lower()))


def open_app(app_id):
    if app_id not in apps():  # only what the menu shows, not any file
        return "This app is not installed any more"
    if WINDOWS:
        os.startfile(app_id)
        return None
    return start(["gio", "launch", app_id] if LINUX else ["open", "-a", app_id])


class Buttons:
    """The user's own commands, kept in buttons.json: [{"name": "...", "cmd": "..."}]"""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def load(self):
        try:
            items = json.loads(self.path.read_text(encoding="utf-8"))
            return [{"name": str(b["name"]), "cmd": str(b["cmd"])} for b in items]
        except FileNotFoundError:
            return []
        except (ValueError, KeyError, TypeError) as exc:
            print(f"[!] {self.path.name} is not valid: {exc}")
            return []

    def save(self, items):
        self.path.write_text(json.dumps(items, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    def add(self, name, cmd):
        name, cmd = str(name).strip()[:40], str(cmd).strip()
        if name and cmd:
            with self.lock:
                self.save([b for b in self.load() if b["name"] != name] + [{"name": name, "cmd": cmd}])

    def remove(self, name):
        with self.lock:
            self.save([b for b in self.load() if b["name"] != name])

    def run(self, name):
        cmd = next((b["cmd"] for b in self.load() if b["name"] == name), None)
        if cmd is None:
            return "This button does not exist any more"
        return start(["cmd", "/c", cmd] if WINDOWS else [os.environ.get("SHELL") or "/bin/sh", "-c", cmd])


# ---- what is playing on the PC (Linux: MPRIS, which browsers and media players offer)
MPRIS = "org.mpris.MediaPlayer2"


def _session_bus():
    try:
        from gi.repository import Gio, GLib
        return Gio.bus_get_sync(Gio.BusType.SESSION, None), Gio, GLib
    except Exception:
        return None, None, None


def _player():
    """(bus, name, properties) of the player to show: the one playing, else a paused one, else any."""
    bus, Gio, GLib = _session_bus() if LINUX else (None, None, None)
    if not bus:
        return None, None, {}
    try:
        names = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                              None, None, Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
    except GLib.Error:
        return None, None, {}
    best, rank = (None, {}), 9
    for name in (n for n in names if n.startswith(MPRIS + ".")):
        try:
            props = bus.call_sync(name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "GetAll",
                                  GLib.Variant("(s)", (MPRIS + ".Player",)), None, Gio.DBusCallFlags.NONE, 1000,
                                  None).unpack()[0]
        except GLib.Error:
            continue
        r = {"Playing": 0, "Paused": 1}.get(props.get("PlaybackStatus"), 2)
        if r < rank:
            best, rank = (name, props), r
    return bus, best[0], best[1]


def _volume():
    try:
        out = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True, text=True,
                             timeout=3).stdout  # "Volume: 0.45 [MUTED]"
        return round(float(out.split()[1]), 2), "MUTED" in out
    except (OSError, IndexError, ValueError, subprocess.SubprocessError):
        return None, False


def media_state():
    """What plays right now and how loud, as far as this PC tells."""
    _, name, props = _player()
    meta = props.get("Metadata", {})
    artist = meta.get("xesam:artist") or []
    volume, muted = _volume() if LINUX and shutil.which("wpctl") else (None, False)
    return {"player": bool(name), "title": str(meta.get("xesam:title", "")),
            "artist": ", ".join(artist) if isinstance(artist, list) else str(artist),
            "playing": props.get("PlaybackStatus") == "Playing", "volume": volume, "muted": muted}


MEDIA_CALLS = {"play_pause": "PlayPause", "next": "Next", "previous": "Previous"}


def media_do(what, value=None):
    """Controls the player or the volume. False when this PC cannot do it this way: then the caller
    presses the media keys instead."""
    if what in MEDIA_CALLS:
        bus, name, _ = _player()
        if not name:
            return False
        from gi.repository import Gio
        try:
            bus.call_sync(name, "/org/mpris/MediaPlayer2", MPRIS + ".Player", MEDIA_CALLS[what], None, None,
                          Gio.DBusCallFlags.NONE, 2000, None)
            return True
        except Exception:
            return False
    if not (LINUX and shutil.which("wpctl")):
        return False
    if what == "volume":
        level = min(max(float(value), 0.0), 1.0)
        cmd = ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{level:.2f}"]
    elif what == "mute":
        cmd = ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]
    else:
        return False
    return subprocess.run(cmd, capture_output=True, timeout=3).returncode == 0

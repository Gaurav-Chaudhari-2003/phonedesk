"""Wayland backend: screen, mouse, keyboard and clipboard through xdg-desktop-portal.

Wayland does not let a program read the screen or inject input the X11 way (the capture is
just black). The supported route is the RemoteDesktop portal: the user allows it once in a
system dialog, then frames arrive over PipeWire and input goes back over D-Bus.
"""
import itertools
import math
import os
import re
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

BUS = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
REMOTE = "org.freedesktop.portal.RemoteDesktop"
CAST = "org.freedesktop.portal.ScreenCast"
CLIP = "org.freedesktop.portal.Clipboard"
TEXT_MIMES = ["text/plain;charset=utf-8", "text/plain", "UTF8_STRING"]

# Linux evdev codes (linux/input-event-codes.h)
BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}
KEYS = {
    "esc": 1, "backspace": 14, "tab": 15, "enter": 28, "ctrl": 29, "shift": 42, "alt": 56,
    "space": 57, "caps_lock": 58, "f11": 87, "f12": 88, "print_screen": 99, "home": 102, "up": 103,
    "page_up": 104, "left": 105, "right": 106, "end": 107, "down": 108, "page_down": 109,
    "insert": 110, "delete": 111, "media_volume_mute": 113, "media_volume_down": 114,
    "media_volume_up": 115, "cmd": 125, "menu": 127, "media_next": 163, "media_play_pause": 164,
    "media_previous": 165, **{f"f{i}": 58 + i for i in range(1, 11)},
}


# GPU buffers first: with plain memory GNOME sends no frames while an app is full screen.
# With max-framerate the desktop sends only about as many frames as the phones show, so we
# convert none that nobody would see. GNOME keeps whole refreshes between frames: on a 60 Hz
# screen a limit of 30 gives about 20 frames a second, 20 gives 15, 10 gives 9.
CONVERTERS = [
    "video/x-raw(memory:DMABuf),max-framerate={rate}/1 ! glupload ! glcolorconvert ! gldownload",
    "video/x-raw(memory:DMABuf) ! glupload ! glcolorconvert ! gldownload",
    "videoconvert",
]


class Cancelled(Exception):
    """The user pressed Cancel in the permission dialog."""


def char_keysym(ch):
    o = ord(ch)
    return o if 0x20 <= o <= 0x7E or 0xA0 <= o <= 0xFF else 0x01000000 | o


class Screen:
    """One shared monitor: its position on the desktop and a PipeWire pipeline for its pixels."""

    def __init__(self, node, props, fd, rate):
        self.node = node
        self.rate = rate
        self.left, self.top = props.get("position", (0, 0))
        self.width, self.height = props["size"]
        self.lock = threading.Lock()
        self.frame = None  # (width, height, stride, bytes)
        self.stamp = 0
        self.fd = fd
        self.pipe = None
        self.convert = None
        for convert in CONVERTERS:
            if self._play(convert):
                self.convert = convert
                if convert != CONVERTERS[0]:
                    print(f"[..] Screen picture through: {convert}")
                break
        else:
            print("[!] The desktop gives no picture yet")

    def _start(self, convert):
        try:
            pipe = Gst.parse_launch(
                f"pipewiresrc fd={self.fd} path={self.node} do-timestamp=true ! "
                f"{convert.format(rate=self.rate)} ! "
                "video/x-raw,format=BGRx ! appsink name=sink max-buffers=1 drop=true sync=false")
        except GLib.Error as exc:  # a GStreamer plugin is not installed
            print(f"[!] {exc.message}")
            return False
        with self.lock:
            if self.pipe:
                self.pipe.set_state(Gst.State.NULL)
            self.pipe, self.sink = pipe, pipe.get_by_name("sink")
            pipe.set_state(Gst.State.PLAYING)
        return True

    def _play(self, convert):
        self.frame = None
        return self._start(convert) and self.grab(wait=3)[0] is not None

    def set_rate(self, rate):
        """The frame limit can not change while the stream runs (the picture stops), so restart
        our end of it. The last picture stays, the next one follows within a moment."""
        if rate == self.rate:
            return
        self.rate = rate
        if self.convert and "{rate}" in self.convert:
            self._start(self.convert)

    def grab(self, wait=0):
        """Newest frame and its number. The compositor only sends frames when something changed."""
        with self.lock:
            sample = self.sink.emit("try-pull-sample", int(wait * Gst.SECOND))
            if sample:
                caps = sample.get_caps().get_structure(0)
                w, h = caps.get_value("width"), caps.get_value("height")
                buf = sample.get_buffer()
                data = buf.extract_dup(0, buf.get_size())
                self.frame = (w, h, len(data) // h, data)
                self.stamp += 1
            return self.frame, self.stamp

    def stop(self):
        self.pipe.set_state(Gst.State.NULL)
        try:
            os.close(self.fd)
        except OSError:
            pass


class WaylandDesktop:
    """Screen sharing runs only while a phone is watching: without one the desktop copies no frames
    for us and PhoneDesk uses next to no CPU. It starts again within about a second."""

    IDLE_CLOSE = 15  # seconds without anybody watching before screen sharing stops

    def __init__(self, token_file: Path, stay_awake=True):
        Gst.init(None)
        self.token_file = token_file
        self.conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.sender = self.conn.get_unique_name()[1:].replace(".", "_")
        self.ids = itertools.count(int(time.time()) % 100000)
        self.session = None
        self.screens = []
        self.generation = 0  # goes up on every new session; 0 = never connected
        self.status = "Waiting for permission on the PC"
        self.locked = False
        self.pos = (0.0, 0.0)  # Wayland hides the real pointer position, so we keep our own
        self.clip_text = None  # text we put on the clipboard, None when another app owns it
        self.clip_mimes = []
        self.has_clipboard = False
        self.clip_sent = threading.Event()  # an app has read our clipboard text
        self.closed = threading.Event()
        self.first_result = threading.Event()
        self.users = 0  # phones that want the picture right now
        self.idle_since = time.monotonic()
        self.changed = threading.Event()  # users changed or the desktop closed the session
        self.rate = 30  # frames a second we take from the desktop, see CONVERTERS
        self.inhibit = None  # cookie while the PC is kept awake
        self.lid = None  # open file while closing the lid does nothing
        threading.Thread(target=GLib.MainLoop().run, daemon=True, name="glib").start()
        self._subscribe("org.freedesktop.portal.Session", "Closed", self._on_closed)
        self._subscribe(CLIP, "SelectionTransfer", self._on_transfer)
        self._subscribe(CLIP, "SelectionOwnerChanged", self._on_owner)
        self.stay_awake(stay_awake)
        threading.Thread(target=self._keep_session, daemon=True, name="portal").start()

    # ---------------------------------------------------------------- D-Bus helpers
    def _subscribe(self, iface, signal, fn, path=None):
        return self.conn.signal_subscribe(
            BUS, iface, signal, path, None, Gio.DBusSignalFlags.NONE,
            lambda _c, _s, obj, _i, _n, params: fn(obj, params.unpack()))

    def _call(self, iface, method, sig, *args, fds=False):
        params = GLib.Variant(sig, args)
        if fds:
            reply, fdlist = self.conn.call_with_unix_fd_list_sync(
                BUS, PATH, iface, method, params, None, Gio.DBusCallFlags.NONE, 5000, None, None)
            return fdlist.get(reply.unpack()[0])
        return self.conn.call_sync(
            BUS, PATH, iface, method, params, None, Gio.DBusCallFlags.NONE, 5000, None).unpack()

    def _request(self, iface, method, sig, *args, options=None, timeout=30):
        """Portal request: the method returns at once, the answer comes as a Response signal."""
        token = f"phonedesk{next(self.ids)}"
        done, box = threading.Event(), []

        def on_response(_obj, res):
            box.append(res)
            done.set()

        sub = self._subscribe("org.freedesktop.portal.Request", "Response", on_response,
                              f"{PATH}/request/{self.sender}/{token}")
        try:
            opts = dict(options or {}, handle_token=GLib.Variant("s", token))
            self._call(iface, method, sig, *args, opts)
            if not done.wait(timeout):
                raise TimeoutError(f"{method}: no answer from the desktop")
        finally:
            self.conn.signal_unsubscribe(sub)
        code, result = box[0]
        if code == 1:
            raise Cancelled(method)
        if code:
            raise RuntimeError(f"{method} was refused by the desktop (code {code})")
        return result

    def stay_awake(self, on):
        """A locked or sleeping PC stops remote control, so block idle + suspend while we run."""
        self._ignore_lid(on)
        try:
            if on and self.inhibit is None:
                self.inhibit = self.conn.call_sync(
                    "org.gnome.SessionManager", "/org/gnome/SessionManager", "org.gnome.SessionManager",
                    "Inhibit", GLib.Variant("(susu)", ("PhoneDesk", 0, "Remote control is on", 4 | 8)),
                    None, Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]
            elif not on and self.inhibit is not None:
                cookie, self.inhibit = self.inhibit, None
                self.conn.call_sync(
                    "org.gnome.SessionManager", "/org/gnome/SessionManager", "org.gnome.SessionManager",
                    "Uninhibit", GLib.Variant("(u)", (cookie,)), None, Gio.DBusCallFlags.NONE, 5000, None)
        except GLib.Error as exc:
            print(f"[!] Could not change whether the PC stays awake: {exc.message}")

    def _ignore_lid(self, on):
        """Closing the lid does not count as idle: logind has its own lock for it. Without this lock a power
        cut puts a closed laptop to sleep, even when it may stay awake while charging. An almost empty
        battery still does."""
        try:
            if on and self.lid is None:
                reply, files = Gio.bus_get_sync(Gio.BusType.SYSTEM).call_with_unix_fd_list_sync(
                    "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                    "Inhibit", GLib.Variant("(ssss)", ("handle-lid-switch", "PhoneDesk", "Remote control is on",
                                                       "block")),
                    None, Gio.DBusCallFlags.NONE, 5000, None, None)
                self.lid = files.get(reply.unpack()[0])
            elif not on and self.lid is not None:
                fd, self.lid = self.lid, None
                os.close(fd)
        except GLib.Error as exc:
            print(f"[!] Closing the lid may put the PC to sleep: {exc.message}")

    def limit(self, fps):
        """The most frames a second any watching phone shows. Called from the web server's thread."""
        rate = min(30, math.ceil(fps * 1.25))  # GNOME skips to whole refreshes: leave some room
        if rate != self.rate:
            self.rate = rate
            self.changed.set()

    def want(self, delta):
        """A phone starts (+1) or stops (-1) watching. Called from the web server's thread."""
        self.users += delta
        if self.users <= 0:
            self.idle_since = time.monotonic()
        self.changed.set()

    # ---------------------------------------------------------------- session
    def _locked(self):
        try:
            return self.conn.call_sync(
                "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver",
                "GetActive", None, None, Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]
        except GLib.Error:
            return False

    def _keep_session(self):
        first = True  # the first time even without a phone, so that a missing permission shows at once
        while True:
            if not first and self.users <= 0:
                self.status = "Starting screen sharing…"
                self.changed.wait()
                self.changed.clear()
                continue
            self.locked = self._locked()
            if self.locked:  # GNOME shows its lock screen to nobody but the person at the PC
                self.status = "The PC is locked"
                time.sleep(2)
                continue
            self.status = ("Starting screen sharing…" if self.token_file.exists()
                           else "Waiting for permission on the PC")
            self.closed.clear()
            try:
                self._open_session()
            except Cancelled:
                self.status = "Permission was denied on the PC. Start PhoneDesk again to retry"
                print(f"[!] {self.status}")
                self.first_result.set()
                return
            except Exception as exc:
                print(f"[!] Screen sharing did not start, retrying: {exc}")
                self._drop()
                time.sleep(5)
                continue
            if first:
                print("[ok] Screen sharing and control are on")
            first = False
            self.first_result.set()
            if self._serve():
                print("[!] The desktop stopped screen sharing (screen locked?)")
                time.sleep(1)
            self._drop()

    def _serve(self):
        """Waits while the session is in use. True when the desktop ended it, False when idle."""
        while True:
            if self.closed.is_set():
                return True
            for scr in self.screens:
                scr.set_rate(self.rate)
            if self.users > 0:
                self.changed.wait()
            else:
                left = self.idle_since + self.IDLE_CLOSE - time.monotonic()
                if left <= 0:
                    return False
                self.changed.wait(left)
            self.changed.clear()

    def _open_session(self):
        res = self._request(REMOTE, "CreateSession", "(a{sv})", options={
            "session_handle_token": GLib.Variant("s", f"phonedesk{next(self.ids)}")})
        self.session = s = res["session_handle"]
        opts = {"types": GLib.Variant("u", 1 | 2), "persist_mode": GLib.Variant("u", 2)}
        if self.token_file.exists():
            opts["restore_token"] = GLib.Variant("s", self.token_file.read_text().strip())
        self._request(REMOTE, "SelectDevices", "(oa{sv})", s, options=opts)
        self._request(CAST, "SelectSources", "(oa{sv})", s, options={
            "types": GLib.Variant("u", 1), "multiple": GLib.Variant("b", True),
            "cursor_mode": GLib.Variant("u", 1)})  # hidden: the phone draws the pointer, no lag
        try:
            self._call(CLIP, "RequestClipboard", "(oa{sv})", s, {})
        except GLib.Error:
            pass
        print("[..] If the PC shows a 'Remote Desktop' dialog: pick the screen, "
              "turn on 'Allow Remote Interaction' and press Share")
        res = self._request(REMOTE, "Start", "(osa{sv})", s, "", timeout=600)
        if res.get("restore_token"):  # single use: each start returns the next one
            self.token_file.touch(mode=0o600)
            self.token_file.write_text(res["restore_token"])
        if not res.get("devices", 0) & 2:
            print("[!] 'Allow Remote Interaction' was off: the phone can only watch")
        self.has_clipboard = bool(res.get("clipboard_enabled"))
        self.clip_text, self.clip_mimes = None, []
        self.screens = [
            Screen(node, props, self._call(CAST, "OpenPipeWireRemote", "(oa{sv})", s, {}, fds=True), self.rate)
            for node, props in res["streams"]]
        first = self.screens[0]
        self.pos = (first.left + first.width / 2, first.top + first.height / 2)
        self.generation += 1

    def _drop(self):
        screens, self.screens = self.screens, []
        for scr in screens:
            scr.stop()
        session, self.session = self.session, None
        if session:
            try:
                self.conn.call_sync(BUS, session, "org.freedesktop.portal.Session", "Close",
                                    None, None, Gio.DBusCallFlags.NONE, 2000, None)
            except GLib.Error:
                pass  # already closed

    def _on_closed(self, obj, _params):
        if obj == self.session:
            self.closed.set()
            self.changed.set()

    # ---------------------------------------------------------------- screen
    def monitors(self):
        """Same shape as mss: entry 0 is 'all screens' (not available here), then each screen."""
        mons = [{"left": s.left, "top": s.top, "width": s.width, "height": s.height}
                for s in self.screens]
        return [{"left": 0, "top": 0, "width": 0, "height": 0}] + mons if mons else []

    def grab(self, idx):
        screens = self.screens
        return screens[idx - 1].grab() if 1 <= idx <= len(screens) else (None, 0)

    # ---------------------------------------------------------------- input
    def _notify(self, method, sig, *args):
        if self.session:
            self._call(REMOTE, "Notify" + method, f"(oa{{sv}}{sig})", self.session, {}, *args)

    @property
    def position(self):
        return self.pos

    @position.setter
    def position(self, xy):
        x, y = xy
        for s in self.screens:
            if s.left <= x < s.left + s.width and s.top <= y < s.top + s.height:
                self.pos = (x, y)
                self._notify("PointerMotionAbsolute", "udd", s.node,
                             float(x - s.left), float(y - s.top))
                return

    def press(self, button):
        self._notify("PointerButton", "iu", button, 1)

    def release(self, button):
        self._notify("PointerButton", "iu", button, 0)

    def click(self, button, count=1):
        for _ in range(count):
            self.press(button)
            self.release(button)

    def scroll(self, dx, dy):
        if dy:
            self._notify("PointerAxisDiscrete", "ui", 0, -dy)
        if dx:
            self._notify("PointerAxisDiscrete", "ui", 1, dx)

    def _key(self, name, state):
        if name in KEYS:
            self._notify("KeyboardKeycode", "iu", KEYS[name], state)
        elif len(name) == 1:
            self._notify("KeyboardKeysym", "iu", char_keysym(name), state)
        else:
            raise ValueError(f"unknown key {name!r}")

    def down(self, name):
        self._key(name, 1)

    def up(self, name):
        self._key(name, 0)

    def type(self, text):
        for run in re.findall(r"[\x20-\x7e\t]+|[^\x20-\x7e\t]+", text):
            if run[0] > "~" and self.has_clipboard:
                self._paste_run(run)
                continue
            for ch in run:
                key = "tab" if ch == "\t" else ch
                self.down(key)
                self.up(key)

    def _paste_run(self, text):
        """Hindi, emoji, € ... are not on the keyboard layout and GNOME drops them: paste instead."""
        before = self.paste()
        self.copy(text)
        time.sleep(0.05)
        self.clip_sent.clear()
        self.down("ctrl")
        self.down("v")
        self.up("v")
        self.up("ctrl")
        self.clip_sent.wait(1)
        time.sleep(0.05)
        if before:
            self.copy(before)  # give the user's own clipboard text back

    def lock(self):
        self.conn.call_sync("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver",
                            "org.gnome.ScreenSaver", "Lock", None, None,
                            Gio.DBusCallFlags.NONE, 5000, None)

    # ---------------------------------------------------------------- clipboard
    def copy(self, text):
        self.clip_text = text
        self._call(CLIP, "SetSelection", "(oa{sv})", self.session,
                   {"mime_types": GLib.Variant("as", TEXT_MIMES)})

    def paste(self):
        if self.clip_text is not None:
            return self.clip_text
        mime = next((m for m in TEXT_MIMES if m in self.clip_mimes), None)
        if not mime:
            return ""
        fd = self._call(CLIP, "SelectionRead", "(os)", self.session, mime, fds=True)
        with os.fdopen(fd, "rb") as fh:
            return fh.read().decode("utf-8", "replace")

    def _on_owner(self, _obj, params):
        session, opts = params
        if session == self.session:
            mimes = opts.get("mime_types", [])
            # GNOME sends this as "(as)", the spec says "as"
            self.clip_mimes = list(mimes[0]) if isinstance(mimes, tuple) else list(mimes)
            if not opts.get("session_is_owner"):
                self.clip_text = None

    def _on_transfer(self, _obj, params):
        session, _mime, serial = params
        if session == self.session:
            threading.Thread(target=self._send_clip, args=(serial,), daemon=True).start()

    def _send_clip(self, serial):
        ok = False
        try:
            fd = self._call(CLIP, "SelectionWrite", "(ou)", self.session, serial, fds=True)
            with os.fdopen(fd, "wb") as fh:
                fh.write((self.clip_text or "").encode())
            ok = True
        except (GLib.Error, OSError) as exc:
            print(f"[clipboard] {exc}")
        self._call(CLIP, "SelectionWriteDone", "(oub)", self.session, serial, ok)
        self.clip_sent.set()

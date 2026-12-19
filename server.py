#!/usr/bin/env python3
"""PhoneDesk - see and control your PC from your phone's browser.

Run this on the PC, open the printed link (or scan the QR code) on your phone.
On the same Wi-Fi the normal link works; with --remote a Cloudflare tunnel gives
an https link that works from any network.
"""
import argparse
import asyncio
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

from aiohttp import WSMsgType, web
from PIL import Image, ImageChops, features

import devices
import media
import pc
import terminal
import unlock

WAYLAND = sys.platform.startswith("linux") and (
    os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY")))

if WAYLAND:  # X11 tools only see a black screen here, see wayland.py
    try:
        import wayland
    except (ImportError, ValueError) as exc:
        print(f"[!] Wayland support is missing: {exc}")
        print("    Run: sudo apt install python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-pipewire")
        print("    then start PhoneDesk with ./start.sh")
        sys.exit(1)
else:
    import mss
    try:
        from pynput.keyboard import Controller as KeyboardController
        from pynput.keyboard import Key, KeyCode
        from pynput.mouse import Button
        from pynput.mouse import Controller as MouseController
    except Exception as exc:  # no display, missing permission...
        print(f"[!] Could not start the input controller (pynput): {exc}")
        sys.exit(1)

try:
    import pyperclip
except ImportError:
    pyperclip = None

try:
    import qrcode
except ImportError:
    qrcode = None

BASE = Path(__file__).resolve().parent
os.environ["PATH"] = str(BASE / "tools") + os.pathsep + os.environ.get("PATH", "")  # cloudflared from the setup
STATIC = BASE / "static"
ENV_FILE = BASE / ".env"
ENV_EXAMPLE = BASE / ".env.example"
OLD_TOKEN_FILE = BASE / ".token"  # where the key was kept before .env
PORTAL_TOKEN_FILE = BASE / ".portal_token"
PUBLIC_FILE = BASE / ".public_url"  # current any-network address, for "./start.sh" while PhoneDesk runs
DEVICES_FILE = BASE / "devices.json"
BUTTONS = pc.Buttons(BASE / "buttons.json")

if sys.platform.startswith("win"):
    PLATFORM = "win"
elif sys.platform == "darwin":
    PLATFORM = "mac"
else:
    PLATFORM = "linux"

WEBP = features.check("webp")
known = None  # devices.Devices, created in main()
shells = {}  # tab number -> terminal.Terminal, started when a phone first opens it
tunnel = None  # Tunnel, created in main() with --remote
desktop = None  # WaylandDesktop, created in main()
mouse = None if WAYLAND else MouseController()

# Capture runs in worker threads; mss objects must stay in the thread that made them.
_tls = threading.local()
capture_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="capture")
# One input thread keeps mouse/keyboard events in the order they arrived.
input_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="input")
work_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="work")  # everything that may take a while

CONFIG = {"token": "", "name": socket.gethostname(), "view_only": False, "terminal": False, "notify": True,
          "upload_dir": Path.home() / "Downloads" / "PhoneDesk", "files_dir": Path.home(),
          "idle_minutes": 30, "keep_awake": True, "low_priority": True}
CLIENTS = {}  # open WebSocket -> id of the phone behind it
ACTIVE = {}  # phone id -> when it last did something (touch, key, terminal...)
MEDIA_USERS = {}  # phone id -> number of its open sound / microphone / camera connections


# --------------------------------------------------------------------------- capture
def _sct():
    sct = getattr(_tls, "sct", None)
    if sct is None:
        sct = _tls.sct = (getattr(mss, "MSS", None) or mss.mss)()
    return sct


def monitors():
    """mss monitor list; index 0 is all screens combined, 1.. are single screens.
    Empty while a Wayland session is still waiting for permission."""
    if WAYLAND:
        return desktop.monitors()
    return [dict(m) for m in _sct().monitors]


def grab(mon_idx):
    """(width, height, stride, BGRX bytes) and a stamp that changes when the picture does."""
    if WAYLAND:
        return desktop.grab(mon_idx)
    sct = _sct()
    mons = sct.monitors
    shot = sct.grab(mons[mon_idx] if 0 <= mon_idx < len(mons) else mons[1])
    raw = bytes(shot.bgra)
    return (shot.width, shot.height, shot.width * 4, raw), zlib.crc32(raw)


TILE_W, TILE_H = 256, 64  # the picture is compared and sharpened in tiles of this size
CALM = 2.0  # seconds without changes and without input, after which the screen is checked less often
SETTLE = 0.25  # seconds a tile has to stay unchanged before it is sent in full sharpness
# How big moving areas are sent, from slow to fast connections: (size, JPEG quality)
MOTION = [(0.35, 30), (0.5, 30), (0.5, 45), (0.65, 45), (0.65, 60), (1, 50), (1, 65), (1, 80)]


def changed_boxes(old, new):
    """Areas of the picture that differ, aligned to JPEG's 16 pixel blocks."""
    w, h = new.size
    diff = ImageChops.difference(old, new)
    boxes = []
    for top in range(0, h, TILE_H):
        box = diff.crop((0, top, w, min(top + TILE_H, h))).getbbox()
        if not box:
            continue
        x0, y0 = box[0] // 16 * 16, top + box[1] // 16 * 16
        x1, y1 = min(w, (box[2] + 15) // 16 * 16), min(h, top + (box[3] + 15) // 16 * 16)
        if boxes:  # join with the strip above when that wastes little area
            px0, py0, px1, py1 = boxes[-1]
            j = (min(x0, px0), py0, max(x1, px1), y1)
            parts = (x1 - x0) * (y1 - y0) + (px1 - px0) * (py1 - py0)
            if py1 == y0 and (j[2] - j[0]) * (j[3] - j[1]) <= 1.3 * parts:
                boxes[-1] = j
                continue
        boxes.append((x0, y0, x1, y1))
    return boxes


def encode(img, **options):
    buf = io.BytesIO()
    img.save(buf, **options)
    return buf.getvalue()


def encode_sharp(img, quality):
    """Text and flat areas exactly as on the PC; photos as a very good JPEG, whichever is smaller."""
    jpeg = encode(img, format="JPEG", quality=quality, subsampling=0)
    if not WEBP:
        return jpeg
    exact = encode(img, format="WEBP", lossless=True, quality=0, method=0)
    return exact if len(exact) <= 1.2 * len(jpeg) else jpeg


class Encoder:
    """Turns screen frames into small updates for one phone. Only what changed is sent: at once, as
    good as the connection allows, and again in full sharpness as soon as it stops changing."""

    def __init__(self):
        self.stamp = None
        self.img = None  # the picture the phone has (or is about to have)
        self.rough = {}  # (row, column) of tiles that are not sharp yet -> time of the last change
        self.busy = deque(maxlen=4)  # times of the last big changes
        self.video = None  # media.Video while large areas keep moving
        self.sent_video = False  # kind of the last update
        self.lock = threading.RLock()  # the phone may leave while a frame is being encoded

    def close(self):
        with self.lock:
            if self.video:
                self.video.close()
                self.video = None

    def update(self, mon_idx, scale, level, full_quality, force, video_rate=0):
        """Payload with the changes since the last call, or None. video_rate: bits per second that
        a video may use, 0 when the phone cannot play it."""
        self.sent_video = False
        frame, stamp = grab(mon_idx)
        if frame is None or (stamp == self.stamp and not force):
            return None
        self.stamp = stamp
        w, h, stride, raw = frame
        img = Image.frombytes("RGB", (w, h), raw, "raw", "BGRX", stride)
        if scale < 0.999:
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
        if force or self.img is None or self.img.size != img.size:
            boxes = [(0, 0, *img.size)]
        else:
            boxes = changed_boxes(self.img, img)
        self.img = img
        if not boxes:
            return None
        now = time.perf_counter()
        for x0, y0, x1, y1 in boxes:
            for row in range(y0 // TILE_H, (y1 - 1) // TILE_H + 1):
                for col in range(x0 // TILE_W, (x1 - 1) // TILE_W + 1):
                    self.rough[row, col] = now
        area = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in boxes) / (img.width * img.height)
        if force:
            self.close()  # the phone starts over
        elif area > 0.12:
            self.busy.append(now)
            if video_rate and len(self.busy) == self.busy.maxlen and now - self.busy[0] < 1:
                plain = scale >= 0.999 and stride == w * 4
                data = self._film(img, raw if plain else None, boxes, video_rate)
                if data:
                    return data
        size, quality = MOTION[level]
        if area < 0.06:
            size, quality = 1, max(quality, 70)  # typing and the like: always readable at once
        parts = []
        for box in boxes:
            part = img.crop(box)
            if size < 1:  # the phone stretches it back
                part = part.resize((max(1, int(part.width * size)), max(1, int(part.height * size))),
                                   Image.BILINEAR)
            parts.append((box, encode(part, format="JPEG", quality=min(quality, full_quality))))
        return self._pack(parts)

    def _film(self, img, raw, boxes, rate):
        """The whole picture as the next frame of a video; the phone shows only the changed areas of
        it, so that sharp text beside them stays sharp."""
        fmt = "BGRx" if raw else "RGBx"
        with self.lock:
            if self.video and (self.video.size, self.video.fmt) != (img.size, fmt):
                self.close()
            if not self.video:
                self.video = media.Video(*img.size, fmt)
            data = self.video.encode(raw or img.convert("RGBX").tobytes(), rate)
            if not data:
                self.close()
                return None
            self.sent_video, first, self.video.first = True, self.video.first, False
        return (struct.pack("<HHB", *img.size, len(boxes)) + b"".join(struct.pack("<HHHH", *b) for b in boxes)
                + bytes([first]) + data)

    def sharpen(self, full_quality, budget):
        """Tiles that have settled, in full sharpness: about `budget` bytes of them, or None."""
        limit = time.perf_counter() - SETTLE
        still = sorted(t for t, changed in self.rough.items() if changed < limit)
        if self.img is None:
            return None
        w, h = self.img.size
        parts, size = [], 0
        while still and size < budget:
            row, first = still.pop(0)
            last = first
            while still and still[0] == (row, last + 1):  # neighbours together
                last = still.pop(0)[1]
            for col in range(first, last + 1):
                del self.rough[row, col]
            box = (first * TILE_W, row * TILE_H, min((last + 1) * TILE_W, w), min((row + 1) * TILE_H, h))
            if box[0] < box[2] and box[1] < box[3]:  # else left over from a bigger picture
                data = encode_sharp(self.img.crop(box), full_quality)
                parts.append((box, data))
                size += len(data)
        return self._pack(parts) if parts else None

    def _pack(self, parts):
        heads = b"".join(struct.pack("<HHHHI", x0, y0, x1 - x0, y1 - y0, len(data))
                         for (x0, y0, x1, y1), data in parts)
        return struct.pack("<HHB", *self.img.size, len(parts)) + heads + b"".join(d for _, d in parts)


SENT = [0]  # bytes of pictures and sound sent to all phones
_own = {}


def own_usage():
    """What PhoneDesk itself uses: CPU (share of the whole processor), memory, data to the phones."""
    if not pc.psutil:
        return {}
    me = _own.setdefault("me", pc.psutil.Process())
    now = time.monotonic()
    if "at" not in _own:
        me.cpu_percent(None)  # starts the measurement
        _own.update(at=now, sent=SENT[0])
    elif now - _own["at"] >= 0.5:
        took = now - _own["at"]
        _own["rates"] = {"pdCpu": round(me.cpu_percent(None) / (pc.psutil.cpu_count() or 1), 1),
                         "pdSent": round((SENT[0] - _own["sent"]) / took)}
        _own.update(at=now, sent=SENT[0])
    return {"pdMem": me.memory_info().rss, **_own.get("rates", {})}


class Link:
    """Estimates the speed of the connection from the phone's acks, so that we never queue up
    more than a moment of data: queued data is exactly what feels like a high ping."""

    MAX_QUEUE = 0.08  # seconds of data allowed to be under way when adding another update

    def __init__(self):
        self.sent = deque()  # (time, bytes) of updates not acknowledged yet
        self.trips = deque(maxlen=40)
        self.speed = 250_000.0  # bytes per second
        self.last_ack = 0.0

    def ready(self, now):
        if self.sent and now - self.sent[-1][0] > 3:
            self.sent.clear()  # phone never acknowledged; don't stall forever
        return not self.sent or (
            len(self.sent) < 4 and sum(n for _, n in self.sent) / self.speed < self.MAX_QUEUE)

    def on_send(self, size):
        self.sent.append((time.perf_counter(), size))
        SENT[0] += size

    def on_ack(self):
        if not self.sent:
            return
        now = time.perf_counter()
        at, size = self.sent.popleft()
        self.trips.append(now - at)
        if size > 4000:  # tiny updates say nothing about speed
            took = now - max(at + min(self.trips), self.last_ack)
            self.speed += 0.3 * (min(size / max(took, 0.004), 5e6) - self.speed)
        self.last_ack = now


def cursor_on(mon):
    """Cursor position as 0..65535 within the monitor, or None when it is elsewhere."""
    try:
        x, y = mouse.position
    except Exception:
        return None
    nx = (x - mon["left"]) / mon["width"]
    ny = (y - mon["top"]) / mon["height"]
    if 0 <= nx <= 1 and 0 <= ny <= 1:
        return int(nx * 65535), int(ny * 65535)
    return None


def frame_header(kind, cur):
    flags = kind | (2 if cur else 0)  # kind: 0 = only the pointer, 4 = pictures, 8 = video
    cx, cy = cur if cur else (0, 0)
    return struct.pack("<BHH", flags, cx, cy)


# --------------------------------------------------------------------------- input
KEY_ALIASES = {
    "win": "cmd", "super": "cmd", "meta": "cmd", "command": "cmd", "option": "alt",
    "control": "ctrl", "escape": "esc", "return": "enter", "pgup": "page_up",
    "pgdn": "page_down", "pageup": "page_up", "pagedown": "page_down", "del": "delete",
    "prtsc": "print_screen", "ins": "insert",
}
MOUSE_BUTTONS = wayland.BUTTONS if WAYLAND else {
    "left": Button.left, "right": Button.right, "middle": Button.middle}


def key_name(name):
    low = KEY_ALIASES.get(name.lower(), name.lower())
    return low if len(low) > 1 else name


def to_key(name):
    low = KEY_ALIASES.get(name.lower(), name.lower())
    if low in Key.__members__:
        return Key[low]
    if len(name) == 1:
        return KeyCode.from_char(name)
    raise ValueError(f"unknown key {name!r}")


class PynputKeyboard:
    """Windows / macOS: pynput injects real input events (Unicode typing included)."""

    def __init__(self):
        self.c = KeyboardController()

    def down(self, name):
        self.c.press(to_key(name))

    def up(self, name):
        self.c.release(to_key(name))

    def type(self, text):
        self.c.type(text)


class XTestKeyboard:
    """Linux / X11: pynput sends ordinary letters as synthetic events, which many apps
    (terminals, Firefox...) ignore. XTEST events look like a real keyboard to every app."""

    def __init__(self):
        import Xlib.display
        from Xlib import X, XK
        from Xlib.ext import xtest
        self.X, self.XK, self.xtest = X, XK, xtest
        self.d = Xlib.display.Display()
        self.shift = self.d.keysym_to_keycode(XK.XK_Shift_L)
        self.spare = None
        self.held = {}

    @staticmethod
    def char_keysym(ch):
        o = ord(ch)
        if 0x20 <= o <= 0x7E or 0xA0 <= o <= 0xFF:
            return o  # Latin-1 keysyms equal their code points
        return 0x01000000 | o  # Unicode keysym

    def keysym(self, name):
        if len(name) == 1:
            return self.char_keysym(name)
        return to_key(name).value.vk

    def resolve(self, ks):
        for kc, idx in self.d.keysym_to_keycodes(ks):
            if idx in (0, 1):
                return kc, idx == 1
        if self.spare is None:  # keysym not on the keyboard: map it onto an unused keycode
            lo, hi = self.d.display.info.min_keycode, self.d.display.info.max_keycode
            mapping = self.d.get_keyboard_mapping(lo, hi - lo + 1)
            for i in range(len(mapping) - 1, -1, -1):
                if not any(mapping[i]):
                    self.spare = lo + i
                    break
        if self.spare is None:
            raise ValueError(f"no free keycode for keysym {ks:#x}")
        self.d.change_keyboard_mapping(self.spare, [(ks, ks)])
        self.d.sync()
        time.sleep(0.03)  # let apps pick up the new mapping
        return self.spare, False

    def fake(self, kc, down):
        self.xtest.fake_input(self.d, self.X.KeyPress if down else self.X.KeyRelease, kc)

    def down(self, name):
        kc, shifted = self.resolve(self.keysym(name))
        self.held[name] = (kc, shifted)
        if shifted:
            self.fake(self.shift, True)
        self.fake(kc, True)
        self.d.sync()

    def up(self, name):
        kc, shifted = self.held.pop(name, None) or self.resolve(self.keysym(name))
        self.fake(kc, False)
        if shifted:
            self.fake(self.shift, False)
        self.d.sync()

    def type(self, text):
        for ch in text:
            self.down(ch)
            self.up(ch)


_kb = None


def kb():  # created lazily inside the input thread
    global _kb
    if WAYLAND:
        return desktop
    if _kb is None:
        _kb = XTestKeyboard() if PLATFORM == "linux" else PynputKeyboard()
    return _kb


def tap_key(name):
    name = key_name(name)
    kb().down(name)
    kb().up(name)


def press_combo(names):
    names = [key_name(n) for n in names]
    for n in names:
        kb().down(n)
    for n in reversed(names):
        kb().up(n)


def type_text(text):
    for i, line in enumerate(text.split("\n")):
        if i:
            tap_key("enter")
        if line:
            kb().type(line)


def lock_screen():
    if WAYLAND:
        desktop.lock()
    elif PLATFORM == "win":
        import ctypes
        ctypes.windll.user32.LockWorkStation()
    elif PLATFORM == "mac":
        press_combo(["ctrl", "cmd", "q"])
    else:
        for cmd in (["loginctl", "lock-session"], ["xdg-screensaver", "lock"]):
            try:
                subprocess.run(cmd, check=True, timeout=5)
                return
            except Exception:
                continue


def abs_point(mon, x, y):
    x = min(max(float(x), 0.0), 1.0)
    y = min(max(float(y), 0.0), 1.0)
    return (int(mon["left"] + x * (mon["width"] - 1)), int(mon["top"] + y * (mon["height"] - 1)))


def handle_input(msg, mon):
    t = msg.get("t")
    if t == "move":
        mouse.position = abs_point(mon, msg["x"], msg["y"])
    elif t == "rel":
        mouse.move(int(msg.get("dx", 0)), int(msg.get("dy", 0)))
    elif t in ("down", "up"):
        btn = MOUSE_BUTTONS.get(msg.get("b"), MOUSE_BUTTONS["left"])
        if "x" in msg:
            mouse.position = abs_point(mon, msg["x"], msg["y"])
        (mouse.press if t == "down" else mouse.release)(btn)
    elif t == "click":
        btn = MOUSE_BUTTONS.get(msg.get("b"), MOUSE_BUTTONS["left"])
        if "x" in msg:
            mouse.position = abs_point(mon, msg["x"], msg["y"])
        mods = [key_name(str(m)) for m in msg.get("mods", [])]
        for m in mods:
            kb().down(m)
        mouse.click(btn, int(msg.get("n", 1)))
        for m in reversed(mods):
            kb().up(m)
    elif t == "scroll":
        mouse.scroll(int(msg.get("dx", 0)), int(msg.get("dy", 0)))
    elif t == "key":
        tap_key(str(msg["k"]))
    elif t == "combo":
        press_combo(msg["keys"])
    elif t == "edit":  # text typed on the phone keyboard: backspaces then new text
        for _ in range(min(int(msg.get("bs", 0)), 200)):
            tap_key("backspace")
        if msg.get("s"):
            type_text(msg["s"])
    elif t == "lock":
        lock_screen()


def clipboard():
    return desktop if WAYLAND else pyperclip


def has_clipboard():
    return desktop.has_clipboard if WAYLAND else pyperclip is not None


def clip_get():
    try:
        return clipboard().paste() if has_clipboard() else ""
    except Exception as exc:
        return f"(clipboard error: {exc})"


def clip_set(text):
    try:
        if has_clipboard():
            clipboard().copy(text)
    except Exception as exc:
        print(f"[clipboard] {exc}")


def safe_input(msg, mon):
    try:
        handle_input(msg, mon)
    except Exception as exc:
        print(f"[input] {msg.get('t')}: {exc}")


# --------------------------------------------------------------------------- web
def authed(given):
    return bool(given) and secrets.compare_digest(given.encode(), CONFIG["token"].encode())



WATCHERS = set()  # phones that want the picture right now


def limit_capture():
    """The desktop sends no more frames than the fastest watching phone shows."""
    if WAYLAND and WATCHERS:
        desktop.limit(max(cl.fps for cl in WATCHERS))


class Client:
    def __init__(self):
        self.mon_idx = 1
        self.fps = 15
        self.scale = 1.0
        self.quality = 85
        self.force = True
        self.link = Link()
        self.video = False  # the phone can play our video
        self.paused = False  # the phone shows the terminal or is put away: do not send pictures
        self.held = set()  # mouse buttons this phone is holding down
        self.watching = False
        self.last_input = 0.0  # when this phone last touched or typed
        self.wake = asyncio.Event()  # breaks a calm wait as soon as the phone does something

    def poke(self):
        self.last_input = time.perf_counter()
        self.wake.set()

    def watch(self, on):
        if WAYLAND and on != self.watching:
            self.watching = on
            if on:
                WATCHERS.add(self)
            else:
                WATCHERS.discard(self)
            limit_capture()
            desktop.want(1 if on else -1)

    def configure(self, msg):
        if "fps" in msg:
            self.fps = min(max(float(msg["fps"]), 1), 30)
            limit_capture()
        if "scale" in msg:
            self.scale = min(max(float(msg["scale"]), 0.2), 1.0)
        if "quality" in msg:
            self.quality = min(max(int(msg["quality"]), 10), 95)
        if "monitor" in msg:
            self.mon_idx = int(msg["monitor"])
        if "video" in msg:
            self.video = bool(msg["video"]) and media.HAS_VIDEO
        self.force = True

    def pick_monitor(self, mons):
        low = 1 if WAYLAND else 0  # no "all screens" picture on Wayland
        if not low <= self.mon_idx < len(mons):
            self.mon_idx = 1
        return mons[self.mon_idx]


async def send_hello(ws, mons):
    await ws.send_json({
        "t": "hello", "platform": PLATFORM, "host": CONFIG["name"],
        "viewOnly": CONFIG["view_only"], "clipboard": has_clipboard(),
        "monitors": [{"i": i, "w": m["width"], "h": m["height"]} for i, m in enumerate(mons)],
    })


async def stream(ws, cl):
    enc = Encoder()
    try:
        await stream_pictures(ws, cl, enc)
    finally:
        cl.watch(False)
        await asyncio.shield(asyncio.get_running_loop().run_in_executor(capture_pool, enc.close))


async def stream_pictures(ws, cl, enc):
    loop = asyncio.get_running_loop()
    last_cur, next_frame, sharp_turn = "none", 0.0, False
    link, level = cl.link, 3.0  # place in MOTION, follows the speed of the connection
    shown, waiting = None, None  # session the phone knows about, last "please wait" text
    last_change = time.perf_counter()
    while not ws.closed:
        cl.watch(not cl.paused)  # nobody looking: the desktop stops sharing the screen after a while
        if cl.paused:
            await asyncio.sleep(0.1)
            continue
        mons = monitors()
        if not mons:  # Wayland: no permission yet, or the PC is locked
            if desktop.status != waiting:
                waiting, shown = desktop.status, None
                await ws.send_json({"t": "wait", "text": waiting,
                                    "locked": desktop.locked and not CONFIG["view_only"]})
            await asyncio.sleep(0.3)
            continue
        generation = desktop.generation if WAYLAND else 1
        if generation != shown:
            shown, waiting, cl.force = generation, None, True
            link.sent.clear()
            await send_hello(ws, mons)
        now = time.perf_counter()
        cur = cursor_on(cl.pick_monitor(mons))
        if cur != last_cur:  # tiny cursor-only update, sent even between frames
            await ws.send_bytes(frame_header(0, cur))
            last_cur = cur
        # Nothing moved and nobody touched the phone for a while: look 5 times a second instead of up to 30,
        # and wake up at once when the phone does something. A still screen then costs next to nothing.
        calm = now - max(last_change, cl.last_input) > CALM
        if now >= next_frame and link.ready(now):
            next_frame = now + (max(1 / cl.fps, 0.2) if calm else 1 / cl.fps)
            force, cl.force = cl.force, False
            level = min(max(level, 0), len(MOTION) - 1)
            data = None
            # Take turns: a video in one corner must not keep the text beside it blurry.
            sharp_turn = not sharp_turn and not force
            if sharp_turn:
                enc.sent_video = False
                data = await loop.run_in_executor(capture_pool, enc.sharpen, cl.quality, link.speed * 0.06)
            if not data:
                data = await loop.run_in_executor(
                    capture_pool, enc.update, cl.mon_idx, cl.scale, int(level), cl.quality, force,
                    link.speed * 8 * 0.7 if cl.video else 0)
                if data and not enc.sent_video:
                    cost = len(data) / link.speed  # seconds this update keeps the connection busy
                    level += -1 if cost > 0.08 else 0.34 if cost < 0.035 else 0
                elif force and not data:
                    cl.force = True  # nothing captured yet, keep asking
            if data:
                last_change = time.perf_counter()
                link.on_send(len(data))
                await ws.send_bytes(frame_header(8 if enc.sent_video else 4, cur) + data)
        if calm:
            cl.wake.clear()
            try:
                await asyncio.wait_for(cl.wake.wait(), 0.1)
            except asyncio.TimeoutError:
                pass
            if cl.last_input > last_change:
                next_frame = 0.0  # the phone did something: look at once
        else:
            await asyncio.sleep(1 / 60)


async def run_stream(ws, cl):
    try:
        await stream(ws, cl)
    except (ConnectionError, asyncio.CancelledError):
        pass
    except Exception as exc:  # never leave the phone on a silent black screen
        print(f"[stream] {type(exc).__name__}: {exc}")
        await ws.close()


def caller(request):
    return (request.headers.get("CF-Connecting-IP") or request.headers.get("X-Forwarded-For")
            or request.remote)


def allowed_request(request):
    """For plain HTTP requests: right key and an allowed phone."""
    return authed(request.headers.get("X-Token", "")) and known.allowed(request.headers.get("X-Device"))


async def open_ws(request):
    """The WebSocket and the phone's entry, or the closed WebSocket and None.

    Key and phone identity come in the first message, so they never show up in URLs or proxy logs."""
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20, compress=False)
    await ws.prepare(request)
    peer = caller(request)
    try:
        msg = await ws.receive_json(timeout=10)
        good = msg.get("t") == "auth" and authed(str(msg.get("k", "")))
    except (TypeError, ValueError, AttributeError, asyncio.TimeoutError):
        good = False
    if not good:
        print(f"[!] Rejected a connection with a wrong key from {peer}")
        await asyncio.sleep(1)
        await ws.close(code=4403, message=b"bad key")
        return ws, None
    secret = str(msg.get("d") or "")
    if len(secret) < 20:  # a page from before phones had to be allowed
        await ws.send_json({"t": "wait", "text": "PhoneDesk was updated. Please reload this page."})
        async for _ in ws:
            pass
        return ws, None
    ws.hello = msg
    if request.path != "/ws":  # terminal and sound: only for phones that are already in
        dev = known.allowed(secret)
    else:
        dev = known.knock(secret, msg.get("name", ""), peer)
        if dev and dev["status"] == devices.PENDING:
            dev = await wait_for_answer(ws, dev)
    if not dev and not ws.closed:
        await ws.close(code=4404, message=b"not allowed")
    return ws, dev


QUESTIONS = {}  # phone id -> devices.Question shown on the PC


async def wait_for_answer(ws, dev):
    """Keeps a new phone waiting until somebody allows it. Returns its entry or None."""
    loop, dev_id = asyncio.get_running_loop(), dev["id"]
    print(f"[?] New phone: {dev['name']} ({dev['ip']}), code {dev['code']}. Allow it in the notification, "
          f"on a connected phone, or with: python server.py --allow {dev['code']}", flush=True)
    await ws.send_json({"t": "pending", "code": dev["code"]})

    def answer(yes):
        if known.status(dev_id) == devices.PENDING:
            known.set(dev_id, devices.ALLOWED if yes else devices.BLOCKED)

    if dev_id not in QUESTIONS:
        QUESTIONS[dev_id] = devices.Question(dev, answer)
    await tell_phones()
    try:
        end = loop.time() + devices.WAIT
        while loop.time() < end:
            status = known.status(dev_id)
            if status != devices.PENDING:
                return known.find(dev_id) if status == devices.ALLOWED else None
            try:
                m = await ws.receive(timeout=0.5)
                if m.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED, WSMsgType.ERROR):
                    return None
            except asyncio.TimeoutError:
                pass
        return None
    finally:
        if known.status(dev_id) != devices.PENDING or loop.time() >= end:
            q = QUESTIONS.pop(dev_id, None)
            if q:
                q.close()
        await tell_phones()


async def tell_phones():
    """Sends the list of phones to everyone who is connected, so that their pages stay current."""
    online = set(CLIENTS.values())
    items = [dict(d, online=d["id"] in online) for d in known.listing()]
    for ws, dev_id in list(CLIENTS.items()):
        if getattr(ws, "is_screen", False):
            try:
                await asyncio.wait_for(ws.send_json({"t": "devices", "me": dev_id, "items": items}), 2)
            except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                pass


async def manage_device(msg):
    dev_id, do = str(msg.get("id", "")), msg.get("do")
    if not known.find(dev_id):
        return
    if do == "remove":
        known.remove(dev_id)
    elif do in ("allow", "block"):
        known.set(dev_id, devices.ALLOWED if do == "allow" else devices.BLOCKED)
    await drop_unknown()
    await tell_phones()


async def drop_unknown():
    """Disconnects phones that are no longer allowed."""
    for ws, dev_id in list(CLIENTS.items()):
        if known.status(dev_id) != devices.ALLOWED:
            CLIENTS.pop(ws, None)
            asyncio.ensure_future(ws.close(code=4404, message=b"not allowed"))


async def watch_devices(app):
    """Notices when the command line changed the list."""
    async def run():
        last = None
        while True:
            await asyncio.sleep(2)
            now = known.listing()
            if last is not None and [(d["id"], d["status"]) for d in now] != last:
                await drop_unknown()
                await tell_phones()
            last = [(d["id"], d["status"]) for d in now]
    task = asyncio.create_task(run())
    yield
    task.cancel()


LAST_NOTE = {}  # phone id -> when its last connection ended


def note_connected(dev):
    """Tells the person at the PC; not again for every short network drop."""
    if CONFIG["notify"] and time.time() - LAST_NOTE.get(dev["id"], 0) > 600:
        devices.notify(f"{dev['name']} is now connected ({dev['ip']})")
    LAST_NOTE[dev["id"]] = time.time()


# ---- settings of the PC that phones may change; kept in .env
PC_SETTINGS = {  # name -> (.env name, stored inverted)
    "idle_minutes": ("PHONEDESK_IDLE_MINUTES", False),
    "terminal": ("PHONEDESK_TERMINAL", False),
    "notify": ("PHONEDESK_NOTIFY", False),
    "keep_awake": ("PHONEDESK_ALLOW_SLEEP", True),
    "low_priority": ("PHONEDESK_LOW_PRIORITY", False),
}
IDLE_CHOICES = (0, 5, 15, 30, 60, 120)  # minutes; 0 = never
IDLE_CHECK = 20  # seconds between looks for unused phones


def pc_settings():
    return {"t": "pcsettings", "items": {k: CONFIG[k] for k in PC_SETTINGS}, "edit": not CONFIG["view_only"],
            "has": {"terminal": terminal.AVAILABLE, "keep_awake": WAYLAND}, "idle": IDLE_CHOICES}


async def tell_screens(msg):
    for ws in [w for w in list(CLIENTS) if getattr(w, "is_screen", False)]:
        try:
            await asyncio.wait_for(ws.send_json(msg), 2)
        except (ConnectionError, RuntimeError, asyncio.TimeoutError):
            pass


async def change_setting(msg):
    name, value = msg.get("name"), msg.get("value")
    if name not in PC_SETTINGS or CONFIG["view_only"]:
        return
    if name == "idle_minutes":
        try:
            value = int(value)
        except (TypeError, ValueError):
            return
        if value not in IDLE_CHOICES:
            return
    else:
        value = bool(value)
    if name == "terminal" and not terminal.AVAILABLE:
        return
    CONFIG[name] = value
    if name == "terminal" and not value:
        for term in shells.values():
            term.close()
    if name == "keep_awake" and WAYLAND:
        await asyncio.get_running_loop().run_in_executor(work_pool, desktop.stay_awake, value)
    env_name, inverted = PC_SETTINGS[name]
    stored = (not value if inverted else value) if isinstance(value, bool) else value
    save_env({env_name: str(stored).lower()})
    print(f"[settings] {name} = {value}", flush=True)
    await tell_screens(pc_settings())


def touch(dev_id):
    ACTIVE[dev_id] = time.monotonic()


def media_use(dev_id, delta):
    MEDIA_USERS[dev_id] = MEDIA_USERS.get(dev_id, 0) + delta
    touch(dev_id)


async def drop_idle(app):
    """Disconnects phones that were not used for a while, so that a forgotten phone does not keep the
    PC busy. Playing sound, the microphone and the camera count as use."""
    async def run():
        while True:
            await asyncio.sleep(IDLE_CHECK)
            limit = CONFIG["idle_minutes"] * 60
            if not limit:
                continue
            now = time.monotonic()
            for ws, dev_id in list(CLIENTS.items()):
                if not MEDIA_USERS.get(dev_id) and now - ACTIVE.get(dev_id, now) > limit:
                    print(f"[-] Disconnected a phone that was not used for {CONFIG['idle_minutes']} min", flush=True)
                    CLIENTS.pop(ws, None)
                    asyncio.ensure_future(ws.close(code=4408, message=b"not used"))
    task = asyncio.create_task(run())
    yield
    task.cancel()


MAX_TABS = 6


async def tell_tabs():
    tabs = sorted(n for n, term in shells.items() if term.alive)
    for term in shells.values():
        for ws in list(term.clients):
            try:
                await ws.send_json({"t": "tabs", "list": tabs})
            except (ConnectionError, RuntimeError):
                pass


async def term_handler(request):
    """The terminal has its own connection, so pictures never hold up typed commands."""
    ws, dev = await open_ws(request)
    if not dev or ws.closed:
        return ws
    if not CONFIG["terminal"]:
        await ws.send_json({"t": "off"})
        await ws.close()
        return ws
    touch(dev["id"])
    tab = ws.hello.get("tab", 1)
    if tab not in range(1, MAX_TABS + 1):
        tab = 1
    if not (tab in shells and shells[tab].alive):
        shells[tab] = terminal.Terminal()
    term = shells[tab]
    print(f"[+] Terminal {tab} opened by {dev['name']} ({dev['ip']})")
    CLIENTS[ws] = dev["id"]
    try:
        await term.attach(ws)
        await tell_tabs()
        first = True
        async for m in ws:
            if m.type != WSMsgType.TEXT:
                continue
            try:
                msg = json.loads(m.data)
                t = msg.get("t")
                if t == "in":
                    term.write(str(msg["s"]))
                    touch(dev["id"])
                elif t == "ack":
                    term.shown(ws, int(msg["n"]))
                elif t == "size":
                    term.resize(msg["cols"], msg["rows"], redraw=first)
                    first = False
                elif t == "end":
                    term.close()
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
    finally:
        term.detach(ws)
        CLIENTS.pop(ws, None)
        await tell_tabs()
        print(f"[-] Terminal closed ({dev['name']})")
    return ws


async def sound_handler(request):
    """What the PC plays, as long as this connection is open."""
    ws, dev = await open_ws(request)
    if not dev or ws.closed:
        return ws
    if not media.HAS_SOUND:
        await ws.close()
        return ws
    CLIENTS[ws] = dev["id"]
    media_use(dev["id"], 1)
    sound = media.Sound(opus=ws.hello.get("codec") == "opus")

    async def forward():
        try:
            while (packet := await sound.queue.get()) is not None:
                await ws.send_bytes(packet)
                SENT[0] += len(packet)
        except (ConnectionError, RuntimeError):
            pass
        await ws.close()

    task = asyncio.create_task(forward())
    try:
        async for _ in ws:
            pass
    finally:
        task.cancel()
        sound.close()
        CLIENTS.pop(ws, None)
        media_use(dev["id"], -1)
    return ws


DEVICES_IN_USE = {}  # "mic" / "camera" -> phone id using it


async def phone_device_handler(request):
    """The phone's microphone or camera as a device of this PC, while this connection is open."""
    ws, dev = await open_ws(request)
    if not dev or ws.closed:
        return ws
    kind = ws.hello.get("kind")
    usable = {"mic": media.HAS_MIC, "camera": media.HAS_CAMERA}.get(kind)
    if not usable or CONFIG["view_only"]:
        await ws.send_json({"t": "error", "text": "This PC cannot use it (it needs Linux with PipeWire)"})
        await ws.close()
        return ws
    if kind in DEVICES_IN_USE:
        await ws.send_json({"t": "error", "text": "Another phone is using it right now"})
        await ws.close()
        return ws
    loop = asyncio.get_running_loop()
    DEVICES_IN_USE[kind] = dev["id"]
    CLIENTS[ws] = dev["id"]
    media_use(dev["id"], 1)
    thing = None
    try:
        thing = await loop.run_in_executor(
            work_pool, lambda: media.Mic(opus=ws.hello.get("codec") == "opus") if kind == "mic" else media.Camera())
        await ws.send_json({"t": "ready"})
        print(f"[+] {dev['name']}: {kind} is on", flush=True)
        async for m in ws:
            if m.type == WSMsgType.BINARY:
                thing.push(m.data)
    except Exception as exc:
        print(f"[{kind}] {type(exc).__name__}: {exc}", flush=True)
    finally:
        if thing:
            await asyncio.shield(loop.run_in_executor(work_pool, thing.close))
            print(f"[-] {dev['name']}: {kind} is off", flush=True)
        DEVICES_IN_USE.pop(kind, None)
        CLIENTS.pop(ws, None)
        media_use(dev["id"], -1)
    return ws


# ---- files on the PC, for the phone to download
TICKETS = {}  # random name in a download address -> (file, time until it is valid)


def inside_files(path):
    """The real path when it lies in the shared folder and is not hidden."""
    root = CONFIG["files_dir"].resolve()
    full = (root / str(path).lstrip("/\\")).resolve()
    hidden = any(p.startswith(".") for p in full.relative_to(root).parts)  # ValueError when outside
    if hidden:
        raise ValueError("hidden")
    return root, full


def list_folder(path):
    try:
        root, folder = inside_files(path)
        items = []
        for entry in os.scandir(folder):
            if not entry.name.startswith("."):
                try:
                    info = entry.stat()
                    items.append({"n": entry.name, "d": entry.is_dir(), "s": info.st_size, "m": int(info.st_mtime)})
                except OSError:
                    continue
        items.sort(key=lambda i: (not i["d"], -i["m"] if not i["d"] else 0, i["n"].lower()))
        where = folder.relative_to(root).as_posix()
        return {"t": "ls", "path": "" if where == "." else where, "items": items[:500], "more": len(items) > 500}
    except (OSError, ValueError):
        return {"t": "ls", "path": "", "items": [], "error": "This folder cannot be opened"}


def make_ticket(path):
    """A download address for one file. It works for ten minutes and needs no key, because the
    phone's download manager cannot send one."""
    now = time.time()
    for old in [k for k, (_, end) in TICKETS.items() if end < now]:
        del TICKETS[old]
    try:
        root, full = inside_files(path)
    except (OSError, ValueError):
        return {"t": "error", "text": "This file cannot be opened"}
    if not (full.is_file() or full.is_dir()):
        return {"t": "error", "text": "This file cannot be opened"}
    ticket = secrets.token_urlsafe(32)
    TICKETS[ticket] = full, now + 600
    name = full.name if full.is_file() else f"{full.name if full != root else 'Home'}.zip"
    return {"t": "ticket", "id": ticket, "name": name}


async def download_handler(request):
    full, end = TICKETS.get(request.match_info["ticket"], (None, 0))
    if end < time.time() or not (full.is_file() or full.is_dir()):
        return web.Response(status=404, text="This download link has expired. Start it again in PhoneDesk.")
    if full.is_dir():
        return await send_zip(request, full)
    name = quote(full.name)
    return web.FileResponse(full, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}",
                                           "Content-Type": "application/octet-stream",
                                           "Cache-Control": "no-store"})


def zip_entries(folder):
    """(file, name in the zip) for everything in the folder: no hidden files, and no links that lead
    out of the shared folder."""
    root = CONFIG["files_dir"].resolve()
    for top, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if name.startswith("."):
                continue
            path = Path(top) / name
            try:
                real = path.resolve()
                real.relative_to(root)
                if real.is_file():
                    yield real, path.relative_to(folder).as_posix()
            except (OSError, ValueError):
                continue


class _ZipOut(io.RawIOBase):
    """What zipfile writes, handed to the web server in big pieces. Stops when the phone went away."""

    def __init__(self, loop, queue, gone):
        self.loop, self.queue, self.gone, self.buf = loop, queue, gone, bytearray()

    def writable(self):
        return True

    def write(self, data):
        if self.gone.is_set():
            raise OSError("the download was stopped")
        self.buf += data
        if len(self.buf) >= 1 << 18:
            self.flush()
        return len(data)

    def flush(self):
        if self.buf:
            chunk, self.buf = bytes(self.buf), bytearray()
            asyncio.run_coroutine_threadsafe(self.queue.put(chunk), self.loop).result()


async def send_zip(request, folder):
    """The folder as a zip file, made while it downloads. Files are stored, not compressed: that keeps
    the PC's CPU free, and photos and videos would hardly get smaller anyway."""
    name = quote(f"{folder.name or 'Home'}.zip")
    resp = web.StreamResponse(headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}",
                                       "Content-Type": "application/zip", "Cache-Control": "no-store"})
    await resp.prepare(request)
    loop, queue, gone = asyncio.get_running_loop(), asyncio.Queue(4), threading.Event()

    def build():
        out = _ZipOut(loop, queue, gone)
        try:
            with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
                for real, arcname in zip_entries(folder):
                    zf.write(real, arcname)
            out.flush()
        except OSError as exc:
            if not gone.is_set():
                print(f"[download] {folder.name}.zip: {exc}")
        finally:
            asyncio.run_coroutine_threadsafe(queue.put(None), loop).result()

    job = loop.run_in_executor(work_pool, build)
    try:
        while (chunk := await queue.get()) is not None:
            await resp.write(chunk)
        await resp.write_eof()
    finally:
        gone.set()
        while not job.done():  # let a waiting writer finish
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                await asyncio.sleep(0.05)
    return resp


def extra(msg):
    """The PC panel and files. Runs in work_pool; returns the answer for the phone or None."""
    t, may_edit = msg["t"], CONFIG["terminal"]  # own commands are as powerful as the terminal
    error, name = None, str(msg.get("name", ""))
    if t == "ls":
        return list_folder(msg.get("path", ""))
    if t == "get":
        return make_ticket(msg.get("path", ""))
    if t == "apps":
        return {"t": "apps", "items": [{"id": k, "n": v} for k, v in pc.apps().items()]}
    if t == "media":
        return {"t": "media", **pc.media_state()}
    if t == "media_do":
        what = str(msg.get("do", ""))
        if not pc.media_do(what, msg.get("value")):  # no player found, or not Linux: the media keys
            key = {"play_pause": "media_play_pause", "next": "media_next", "previous": "media_previous",
                   "mute": "media_volume_mute", "louder": "media_volume_up",
                   "quieter": "media_volume_down"}.get(what)
            if key:
                input_pool.submit(safe_input, {"t": "key", "k": key}, None).result()
        time.sleep(0.3)  # players need a moment before they tell what changed
        return {"t": "media", **pc.media_state()}
    if t == "power":
        print(f"[pc] {name}", flush=True)
        error = pc.power(name)
    elif t == "app":
        error = pc.open_app(str(msg.get("id", "")))
    elif t == "run":
        error = BUTTONS.run(name)
    elif t == "button_add" and may_edit:
        BUTTONS.add(name, msg.get("cmd", ""))
    elif t == "button_del" and may_edit:
        BUTTONS.remove(name)
    if t.startswith("button"):
        return {"t": "buttons", "edit": may_edit, "items": [b["name"] for b in BUTTONS.load()]}
    return {"t": "error", "text": error} if error else None


EXTRAS = {"ls", "get", "apps", "power", "app", "run", "buttons", "button_add", "button_del", "media", "media_do"}
QUIET = {"ack", "ping", "status", "media"}  # messages that do not count as using the phone


async def answer_extra(ws, msg):
    loop = asyncio.get_running_loop()
    try:
        out = await loop.run_in_executor(work_pool, extra, msg)
        if out:
            await ws.send_json(out)
    except (ConnectionError, RuntimeError):
        pass
    except Exception as exc:
        print(f"[pc] {msg.get('t')}: {type(exc).__name__}: {exc}")


async def ws_handler(request):
    ws, dev = await open_ws(request)
    if not dev or ws.closed:
        return ws
    print(f"[+] {dev['name']} connected ({dev['ip']})")
    ws.is_screen = True
    CLIENTS[ws] = dev["id"]
    touch(dev["id"])
    note_connected(dev)
    await ws.send_json({"t": "features", "terminal": CONFIG["terminal"], "sound": media.HAS_SOUND,
                        "mic": media.HAS_MIC, "camera": media.HAS_CAMERA})
    await ws.send_json(pc_settings())
    await tell_phones()
    cl = Client()
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(run_stream(ws, cl))
    try:
        async for m in ws:
            if m.type != WSMsgType.TEXT:
                continue
            try:
                msg = json.loads(m.data)
            except ValueError:
                continue
            t = msg.get("t")
            if t not in QUIET:
                touch(dev["id"])
                cl.poke()
            if t == "ack":
                cl.link.on_ack()
            elif t == "ping":
                await ws.send_json({"t": "pong", "ts": msg.get("ts")})
            elif t == "cfg":
                cl.configure(msg)
            elif t == "pause":
                cl.paused = bool(msg.get("on"))
                cl.force = True
            elif t == "status":
                await ws.send_json({"t": "status", **await loop.run_in_executor(work_pool, pc.status),
                                    **own_usage()})
            elif t == "device":
                await manage_device(msg)
            elif t == "pcset":
                await change_setting(msg)
            elif CONFIG["view_only"]:
                continue
            elif t in EXTRAS:
                asyncio.ensure_future(answer_extra(ws, msg))
            elif t == "clip_get":
                text = await loop.run_in_executor(input_pool, clip_get)
                await ws.send_json({"t": "clip", "text": text})
            elif t == "clip_set":
                loop.run_in_executor(input_pool, clip_set, str(msg.get("text", "")))
            else:
                mons = monitors()
                if not mons:
                    continue
                if t == "down":
                    cl.held.add(msg.get("b", "left"))
                elif t == "up":
                    cl.held.discard(msg.get("b", "left"))
                loop.run_in_executor(input_pool, safe_input, msg, cl.pick_monitor(mons))
    finally:
        task.cancel()
        CLIENTS.pop(ws, None)
        LAST_NOTE[dev["id"]] = time.time()
        for b in cl.held:  # connection lost in the middle of a drag: let go of the button
            loop.run_in_executor(input_pool, safe_input, {"t": "up", "b": b}, None)
        print(f"[-] {dev['name']} disconnected")
        await tell_phones()
    return ws


def unique_path(folder, name):
    name = Path(name.replace("\\", "/")).name.strip() or "file"
    dest = folder / name
    stem, suffix, n = dest.stem, dest.suffix, 1
    while dest.exists():
        dest = folder / f"{stem} ({n}){suffix}"
        n += 1
    return dest


def upload_folder(request):
    """Where to save: the folder chosen on the phone (inside the shared folder), else the upload folder."""
    to = request.query.get("to")
    if to is None:
        return CONFIG["upload_dir"]
    _, folder = inside_files(to)  # ValueError when outside or hidden
    if not folder.is_dir():
        raise ValueError("not a folder")
    return folder


def upload_target(folder, filename, tops):
    """Path for one sent file. A file from a sent folder ("Photos/2024/a.jpg") keeps its folders; a
    folder that already exists on the PC gets a new name instead of being mixed with the old one."""
    parts = [p.replace(":", "_") if PLATFORM == "win" else p  # "C:" would jump to another drive
             for p in filename.replace("\\", "/").split("/") if p.strip() not in ("", ".", "..")]
    if not parts:
        parts = ["file"]
    if len(parts) > 1:
        if parts[0] not in tops:
            tops[parts[0]] = unique_path(folder, parts[0]).name
        folder = folder.joinpath(tops[parts[0]], *parts[1:-1])
        folder.mkdir(parents=True, exist_ok=True)
    return unique_path(folder, parts[-1])


async def upload_handler(request):
    if not allowed_request(request) or CONFIG["view_only"]:
        return web.json_response({"error": "forbidden"}, status=403)
    try:
        folder = upload_folder(request)
    except (OSError, ValueError):
        return web.json_response({"error": "This folder cannot be used"}, status=400)
    folder.mkdir(parents=True, exist_ok=True)
    touch(known.allowed(request.headers.get("X-Device"))["id"])
    reader = await request.multipart()
    saved, tops = [], {}
    while True:
        part = await reader.next()
        if part is None:
            break
        if not part.filename:
            continue
        dest = upload_target(folder, part.filename, tops)
        with open(dest, "wb") as fh:
            while True:
                chunk = await part.read_chunk(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
        saved.append(dest.name)
        print(f"[upload] saved {dest}")
    return web.json_response({"saved": saved, "dir": str(folder)})


async def share_handler(request):
    """Something shared to PhoneDesk from another app. The page's service worker normally keeps it and
    sends it with the key; this only runs when the browser posted here directly."""
    return web.HTTPSeeOther("/?share=0")


async def worker_handler(request):
    return web.FileResponse(STATIC / "sw.js", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


async def fast_handler(request):
    """Address of the low-ping route, for a page that was opened through the permanent link."""
    if not authed(request.headers.get("X-Token", "")):
        await asyncio.sleep(1)
        return web.json_response({"error": "forbidden"}, status=403)
    url = await asyncio.get_running_loop().run_in_executor(work_pool, tunnel.check) if tunnel else None
    return web.json_response({"url": url})


class Guesses:
    """Wrong passwords for the lock screen, of all phones together."""
    MOST, REST = 5, 300

    def __init__(self):
        self.busy = asyncio.Lock()  # one at a time
        self.wrong, self.rest_until = 0, 0.0

    def left(self):
        """Seconds until the next try is allowed."""
        return max(0, int(self.rest_until - time.monotonic() + 0.99))

    def note(self, right):
        self.wrong = 0 if right else self.wrong + 1
        if self.wrong >= self.MOST:
            self.wrong, self.rest_until = 0, time.monotonic() + self.REST


guesses = Guesses()


async def unlock_handler(request):
    """Unlocks the PC with its own password. The password is neither stored nor printed."""
    if not WAYLAND or CONFIG["view_only"] or not allowed_request(request):
        return web.json_response({"error": "This phone may not unlock the PC"}, status=403)
    if request.remote not in ("127.0.0.1", "::1"):  # straight over the Wi-Fi: not encrypted
        return web.json_response({"error": "Open the https link to unlock the PC"}, status=403)
    dev = known.allowed(request.headers.get("X-Device"))
    touch(dev["id"])
    try:
        password = str((await request.json())["password"])
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "No password"}, status=400)
    async with guesses.busy:
        if guesses.left():
            return web.json_response(
                {"error": f"Too many wrong passwords. Try again in {guesses.left()} seconds"}, status=429)
        loop = asyncio.get_running_loop()
        try:
            right = await loop.run_in_executor(None, unlock.right_password, password)
            guesses.note(right)
            if not right:
                print(f"[!] {dev['name']} tried to unlock the PC with a wrong password")
                return web.json_response({"error": "Wrong password"}, status=401)
            await loop.run_in_executor(None, unlock.unlock)
        except (OSError, AttributeError, subprocess.SubprocessError) as exc:
            print(f"[!] Could not unlock the PC: {exc}")
            return web.json_response({"error": "The PC could not be unlocked from here"}, status=500)
    print(f"[ok] {dev['name']} unlocked the PC")
    return web.json_response({"ok": True})


async def index_handler(request):
    return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


async def no_stale_files(request, response):
    if request.path.startswith("/static"):  # phones must not keep running an old app.js
        vendor = request.path.startswith("/static/vendor")  # big, and only changes with its ?v=
        response.headers["Cache-Control"] = "max-age=31536000" if vendor else "no-cache"


async def on_shutdown(app):
    for ws in list(CLIENTS):
        await ws.close()
    for term in shells.values():
        term.close()


def make_app():
    app = web.Application(client_max_size=1 << 20)
    app.router.add_get("/", index_handler)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/term", term_handler)
    app.router.add_get("/sound", sound_handler)
    app.router.add_get("/device", phone_device_handler)
    app.router.add_get("/sw.js", worker_handler)
    app.router.add_post("/share", share_handler)
    app.router.add_get("/download/{ticket}", download_handler)
    app.router.add_get("/api/fast", fast_handler)
    app.router.add_post("/upload", upload_handler)
    app.router.add_post("/api/unlock", unlock_handler)
    app.router.add_static("/static", STATIC)
    app.on_response_prepare.append(no_stale_files)
    app.on_shutdown.append(on_shutdown)
    app.cleanup_ctx.append(watch_devices)
    app.cleanup_ctx.append(drop_idle)
    return app


# --------------------------------------------------------------------------- startup
def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent; picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def read_env():
    """Settings from .env; real environment variables win over the file."""
    env = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and not name.startswith("#"):
                value = value.strip()
                if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                env[name.strip()] = value
    env.update((k, v) for k, v in os.environ.items() if k.startswith("PHONEDESK_"))
    return env


def env_flag(env, name, default=False):
    value = env.get(name, "").lower()
    if not value:
        return default
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    sys.exit(f"[!] {name} in .env must be true or false, not {value!r}")


def save_env(values):
    """Writes NAME=value lines into .env (created from .env.example when missing), keeping all others."""
    source = ENV_FILE if ENV_FILE.exists() else ENV_EXAMPLE
    text = source.read_text(encoding="utf-8-sig") if source.exists() else ""
    for name, value in values.items():
        line = f"{name}={value}"
        text, found = re.subn(rf"(?m)^[ \t]*{name}[ \t]*=.*$", lambda _m: line, text, count=1)
        if not found:
            text = f"{text.rstrip()}\n{line}\n".lstrip()
    ENV_FILE.touch(mode=0o600)
    if os.name == "posix":
        ENV_FILE.chmod(0o600)  # also when the user made the file by hand
    ENV_FILE.write_text(text, encoding="utf-8")


def load_key(env, renew):
    key = env.get("PHONEDESK_KEY", "")
    if renew and "PHONEDESK_KEY" in os.environ:
        sys.exit("[!] --new-key has no effect while the PHONEDESK_KEY environment variable is set")
    if renew or not key:
        old = "" if renew or not OLD_TOKEN_FILE.exists() else OLD_TOKEN_FILE.read_text().strip()
        key = old or secrets.token_urlsafe(12)
        save_env({"PHONEDESK_KEY": key})
        OLD_TOKEN_FILE.unlink(missing_ok=True)
    if not re.fullmatch(r"[A-Za-z0-9_-]{12,}", key):
        sys.exit("[!] PHONEDESK_KEY needs at least 12 letters, digits, - or _ "
                 "(leave it empty to get a random one)")
    return key


def remember_public(base):
    try:
        PUBLIC_FILE.write_text(base + "\n", encoding="utf-8")
    except OSError:
        pass


def show_link(title, base):
    if not (sys.stdout and sys.stdout.isatty()):  # a service or pythonw: keep the key out of logs
        print(f" {title} {base} (run ./start.sh in a terminal to see the full link)", flush=True)
        return
    url = f"{base}/#k={CONFIG['token']}"  # after '#': browsers never send this part to a server
    print("=" * 60)
    print(f" {title}\n   {url}")
    print("=" * 60)
    if qrcode:
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.print_ascii(invert=True)
    sys.stdout.flush()


def tailscale_ip():
    """This PC's private Tailscale address, or None when Tailscale is missing or logged out."""
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or None if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def funnel_link():
    """The permanent Funnel address of this PC, or None."""
    try:
        out = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=5)
        name = json.loads(out.stdout)["Self"]["DNSName"].rstrip(".")
        return f"https://{name}" if name else None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def port_in_use(host, port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1" if host == "0.0.0.0" else host, port)) == 0


class Tunnel:
    """Public https access that opens in any phone browser, no app and no router setup needed.

    Tailscale Funnel gives a link that never changes but its servers can be far away (high ping).
    A Cloudflare quick tunnel is close by but gets a new address on every start. So the phone opens
    the Funnel link and the page then runs its live connection over Cloudflare (see /api/fast).
    With only one of the two available, that one does everything.
    Both run as child processes, so access ends when PhoneDesk stops."""

    FUNNEL = re.compile(r"https://[\w.-]+\.ts\.net")
    CLOUDFLARE = re.compile(r"https://[a-z0-9]+(?:-[a-z0-9]+)+\.trycloudflare\.com")

    def __init__(self, port):
        self.port = port
        self.procs = {}
        self.stopping = False
        self.fast_url = None  # current Cloudflare address, None while it is down
        self.funnel_ok = False
        self.funnel_known = threading.Event()
        threading.Thread(target=self._run_funnel, daemon=True, name="funnel").start()
        self.checking = threading.Lock()
        self.checked = 0.0  # when the fast route was last seen working
        threading.Thread(target=self._run_cloudflare, daemon=True, name="cloudflare").start()
        threading.Thread(target=self._after_sleep, daemon=True, name="wake").start()

    def _run_funnel(self):
        if shutil.which("tailscale"):
            patience = threading.Timer(30, self.funnel_known.set)  # others stop waiting for us then
            patience.daemon = True
            patience.start()
            while not self.stopping:  # right after login Tailscale may still be connecting
                if tailscale_ip() and not self._funnel():
                    break
                time.sleep(5)
        self.funnel_ok = False
        self.funnel_known.set()

    def _run_cloudflare(self):
        if not shutil.which("cloudflared"):
            self.funnel_known.wait(30)
            print("[!] cloudflared is not installed: " + (
                "the link works, but with a higher ping" if self.funnel_ok else "no public link"))
            return
        while not self.stopping:
            self._cloudflare()

    def _lines(self, *cmd):
        proc = self.procs[cmd[0]] = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                     text=True, start_new_session=True)
        for line in proc.stdout:
            yield line.strip()

    def _funnel(self):
        """Runs Funnel until it ends. False when trying again is pointless."""
        tail = []
        for line in self._lines("tailscale", "funnel", "--yes", str(self.port)):
            tail = (tail + [line])[-4:]
            if "login.tailscale.com" in line:  # needs a one-time OK from the account owner
                print("[!] For a link that never changes, open this page once, press Enable and "
                      f"start PhoneDesk again:\n    {line}", flush=True)
                self.procs["tailscale"].terminate()
                return False
            m = self.FUNNEL.search(line)
            if m:
                if not self.funnel_ok:
                    show_link("From ANY network, no app needed (always the same link):", m.group(0))
                    remember_public(m.group(0))
                self.funnel_ok = True
                self.funnel_known.set()
        if not self.stopping:
            print("[!] Tailscale Funnel stopped, trying again: " + " ".join(tail), flush=True)
        return True

    def _cloudflare(self):
        url, tail = None, []
        for line in self._lines("cloudflared", "tunnel", "--no-autoupdate", "--url",
                                f"http://127.0.0.1:{self.port}"):
            tail = (tail + [line])[-4:]
            m = self.CLOUDFLARE.search(line)
            if m and not url:
                url = m.group(0)
            if url and "Registered tunnel connection" in line:
                threading.Thread(target=self._announce, args=(url,), daemon=True).start()
                url = None
        self.fast_url = None
        if not self.stopping:
            print("[!] Tunnel stopped, starting it again (the link will change):")
            print("    " + "\n    ".join(tail), flush=True)
            time.sleep(5)

    def _answers(self, url):
        """Does the Cloudflare address work from outside? None when we cannot tell, e.g. without internet."""
        host = url.split("//")[1]
        try:
            req = urllib.request.Request(f"https://1.1.1.1/dns-query?name={host}&type=A",
                                         headers={"accept": "application/dns-json"})
            with urllib.request.urlopen(req, timeout=3) as res:
                found = [a["data"] for a in json.load(res).get("Answer", []) if a.get("type") == 1]
            if not found:
                return False
            with socket.create_connection((found[0], 443), timeout=3) as raw, \
                    ssl.create_default_context().wrap_socket(raw, server_hostname=host) as tls:
                tls.sendall(f"HEAD / HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
                return int(tls.recv(64).split()[1]) < 500
        except (OSError, ValueError, IndexError):
            return None

    def check(self, fresh=30):
        """The fast route, if it works. After a long sleep of the PC Cloudflare has forgotten the tunnel while
        cloudflared still believes in it: then it is started again. Looks at most every `fresh` seconds."""
        with self.checking:
            url = self.fast_url
            if not url or time.monotonic() - self.checked < fresh:
                return url
            good = self._answers(url)
            if good is False:
                time.sleep(1)
                good = self._answers(url)
            if good:
                self.checked = time.monotonic()
            elif good is False and self.fast_url == url:
                print("[!] The fast route is dead, getting a new one", flush=True)
                self.fast_url = None
                self.procs["cloudflared"].terminate()
            return self.fast_url

    def _after_sleep(self):
        """Nobody can ask for a new address over a dead one, so look by ourselves when the PC woke up."""
        last, look = time.time(), False
        while not self.stopping:
            time.sleep(30)
            now = time.time()
            look = look or now - last > 90
            last = now
            if look:
                before = self.checked
                look = bool(self.check(0)) and self.checked == before  # could not tell: look again

    def _announce(self, url):
        proc = self.procs["cloudflared"]
        # A phone that asks for the new name too early remembers "does not exist" for minutes,
        # so hand it out only once public DNS knows it. DoH: the same must not happen to our router.
        host = url.split("//")[1]
        for _ in range(60):
            time.sleep(2)
            try:
                req = urllib.request.Request(f"https://1.1.1.1/dns-query?name={host}&type=A",
                                             headers={"accept": "application/dns-json"})
                with urllib.request.urlopen(req, timeout=5) as res:
                    if json.load(res).get("Answer"):
                        break
            except (OSError, ValueError):
                pass
        time.sleep(3)
        if proc.poll() is not None:
            return  # this tunnel is already gone again
        self.checked = time.monotonic()
        self.fast_url = url
        print("[ok] Fast route is up", flush=True)
        self.funnel_known.wait(30)
        if not self.funnel_ok:
            show_link("From ANY network, no app needed (link changes on every start):", url)
            remember_public(url)

    def stop(self):
        self.stopping = True
        for proc in self.procs.values():
            proc.terminate()


def lower_priority():
    """Other programs on the PC come first when the CPU is busy; while it is not, PhoneDesk runs at full
    speed. Set before any thread starts, so that all of them (and the tunnels) inherit it."""
    try:
        if PLATFORM == "win":
            import psutil
            psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        else:
            os.nice(5)
    except Exception as exc:
        print(f"[!] Could not lower the priority: {exc}")


def manage_from_terminal(args):
    """--devices, --allow and --remove; a running PhoneDesk notices the changed file by itself."""
    items = known.listing()
    if args.allow:
        dev = next((d for d in items if d["status"] == devices.PENDING and d["code"] == args.allow), None)
        if not dev:
            return f"No phone is waiting with the code {args.allow}"
        known.set(dev["id"], devices.ALLOWED)
        print(f"Allowed: {dev['name']}")
    elif args.remove:
        gone = [d for d in items if args.remove in ("all", d["id"])]
        if not gone:
            return f"No phone with the id {args.remove}"
        for dev in gone:
            known.remove(dev["id"])
            print(f"Removed: {dev['name']}")
    else:
        for d in items:
            seen = time.strftime("%Y-%m-%d %H:%M", time.localtime(d["seen"]))
            print(f"{d['id']}  {d['status']:8} {seen}  {d['name']} ({d['ip']})")
        if not items:
            print("No phones yet")
    return 0


def main():
    global desktop, known, mouse, tunnel
    env = read_env()
    flag = argparse.BooleanOptionalAction
    port = env.get("PHONEDESK_PORT") or "8765"
    ap = argparse.ArgumentParser(description="Control this PC from your phone's browser.",
                                 epilog="Defaults for these options can be set in .env, see .env.example")
    ap.add_argument("--port", type=int, default=port)
    ap.add_argument("--host", default=env.get("PHONEDESK_HOST") or "0.0.0.0",
                    help="address to listen on (default: all)")
    ap.add_argument("--remote", action=flag, default=env_flag(env, "PHONEDESK_REMOTE"),
                    help="also make a link that works from any network")
    ap.add_argument("--allow-sleep", action=flag, default=env_flag(env, "PHONEDESK_ALLOW_SLEEP"),
                    help="let the PC lock/sleep by itself (Wayland)")
    ap.add_argument("--view-only", action=flag, default=env_flag(env, "PHONEDESK_VIEW_ONLY"),
                    help="phone can watch but not control")
    ap.add_argument("--terminal", action=flag, default=env_flag(env, "PHONEDESK_TERMINAL", True),
                    help="let the phone open a terminal (Linux and macOS)")
    ap.add_argument("--new-key", action="store_true", help="make a new access key (old links stop working)")
    ap.add_argument("--upload-dir", default=env.get("PHONEDESK_UPLOAD_DIR"),
                    help="where files sent from the phone are saved")
    ap.add_argument("--devices", action="store_true", help="list the phones that may connect and exit")
    ap.add_argument("--allow", metavar="CODE", help="allow the waiting phone that shows this code and exit")
    ap.add_argument("--remove", metavar="ID", help="remove a phone (see --devices), or 'all', and exit")
    args = ap.parse_args()

    known = devices.Devices(DEVICES_FILE)
    if args.devices or args.allow or args.remove:
        sys.exit(manage_from_terminal(args))

    CONFIG["token"] = load_key(env, args.new_key)
    CONFIG["name"] = env.get("PHONEDESK_NAME") or CONFIG["name"]
    CONFIG["view_only"] = args.view_only
    CONFIG["notify"] = env_flag(env, "PHONEDESK_NOTIFY", True)
    CONFIG["terminal"] = args.terminal and terminal.AVAILABLE and not args.view_only
    CONFIG["keep_awake"] = not args.allow_sleep
    CONFIG["low_priority"] = env_flag(env, "PHONEDESK_LOW_PRIORITY", True)
    try:
        minutes = int(env.get("PHONEDESK_IDLE_MINUTES") or 30)
    except ValueError:
        sys.exit("[!] PHONEDESK_IDLE_MINUTES in .env must be a number of minutes (0 = never)")
    CONFIG["idle_minutes"] = min(IDLE_CHOICES, key=lambda c: abs(c - minutes))
    if args.upload_dir:
        CONFIG["upload_dir"] = Path(args.upload_dir).expanduser()
    if env.get("PHONEDESK_FILES_DIR"):
        CONFIG["files_dir"] = Path(env["PHONEDESK_FILES_DIR"]).expanduser()

    if port_in_use(args.host, args.port):
        if args.new_key:
            sys.exit("The new key is saved. Restart PhoneDesk to use it (./autostart.sh restart),\n"
                     "then run ./start.sh to see the new links.")
        print(f"PhoneDesk is already running (port {args.port}). Your links:")
        show_link("On the same Wi-Fi:", f"http://{lan_ip()}:{args.port}")
        if args.remote and (link := funnel_link()):
            show_link("From ANY network, no app needed (always the same link):", link)
        elif args.remote and PUBLIC_FILE.exists():
            show_link("From ANY network, no app needed (link changes on every start):",
                      PUBLIC_FILE.read_text(encoding="utf-8").strip())
        sys.exit(1)
    if args.remote and not (shutil.which("cloudflared") or shutil.which("tailscale")):
        sys.exit("[!] --remote needs tailscale or cloudflared on this PC")

    if CONFIG["low_priority"]:
        lower_priority()
    print("PhoneDesk is starting" + (" (VIEW ONLY)" if args.view_only else ""))
    if WAYLAND:
        desktop = mouse = wayland.WaylandDesktop(PORTAL_TOKEN_FILE, stay_awake=not args.allow_sleep)
        desktop.first_result.wait(20)
    show_link("On the same Wi-Fi:", f"http://{lan_ip()}:{args.port}")
    if not args.remote and (ts := tailscale_ip()):
        show_link("From ANY network, with Tailscale on the phone (always the same link):",
                  f"http://{ts}:{args.port}")
    print(" Keep the links private. A new phone also has to be allowed once, here on the PC.")
    print(" Press Ctrl+C to stop.\n", flush=True)
    if hasattr(signal, "SIGHUP"):  # terminal window closed: stop cleanly, do not leave tunnels behind
        signal.signal(signal.SIGHUP, signal.default_int_handler)
    PUBLIC_FILE.unlink(missing_ok=True)
    tunnel = Tunnel(args.port) if args.remote else None
    try:
        web.run_app(make_app(), host=args.host, port=args.port, print=None)
    finally:
        if tunnel:
            tunnel.stop()


if __name__ == "__main__":
    main()

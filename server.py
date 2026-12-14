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
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aiohttp import WSMsgType, web
from PIL import Image, ImageChops

import terminal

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
STATIC = BASE / "static"
ENV_FILE = BASE / ".env"
ENV_EXAMPLE = BASE / ".env.example"
OLD_TOKEN_FILE = BASE / ".token"  # where the key was kept before .env
PORTAL_TOKEN_FILE = BASE / ".portal_token"

if sys.platform.startswith("win"):
    PLATFORM = "win"
elif sys.platform == "darwin":
    PLATFORM = "mac"
else:
    PLATFORM = "linux"

shell = None  # terminal.Terminal, started when a phone first opens it
tunnel = None  # Tunnel, created in main() with --remote
desktop = None  # WaylandDesktop, created in main()
mouse = None if WAYLAND else MouseController()

# Capture runs in worker threads; mss objects must stay in the thread that made them.
_tls = threading.local()
capture_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="capture")
# One input thread keeps mouse/keyboard events in the order they arrived.
input_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="input")

CONFIG = {"token": "", "name": socket.gethostname(), "view_only": False, "terminal": False,
          "upload_dir": Path.home() / "Downloads" / "PhoneDesk"}
CLIENTS = set()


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


MIN_QUALITY = 25  # lowest JPEG quality used
HALF_SIZE_BELOW = 15  # wanted quality under this: send big moving areas at half size too
BAND = 64  # the picture is compared and sent in strips of this many pixel rows


def changed_boxes(old, new):
    """Areas of the picture that differ, aligned to JPEG's 16 pixel blocks."""
    w, h = new.size
    diff = ImageChops.difference(old, new)
    boxes = []
    for top in range(0, h, BAND):
        box = diff.crop((0, top, w, min(top + BAND, h))).getbbox()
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


class Encoder:
    """Turns screen frames into small updates for one phone: only what changed is sent."""

    def __init__(self):
        self.stamp = None
        self.img = None  # the picture the phone has (or is about to have)
        self.rough = set()  # strips last sent below full quality, to be sharpened later

    def update(self, mon_idx, scale, quality, full_quality, force):
        """Payload with the changes since the last call, or None."""
        frame, stamp = grab(mon_idx)
        if frame is None or (stamp == self.stamp and not force):
            return None
        self.stamp = stamp
        w, h, stride, raw = frame
        img = Image.frombytes("RGB", (w, h), raw, "raw", "BGRX", stride)
        if scale < 0.999:
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.BILINEAR)
        if force or self.img is None or self.img.size != img.size:
            boxes = [(0, 0, *img.size)]
        else:
            boxes = changed_boxes(self.img, img)
        self.img = img
        if not boxes:
            return None
        for _, y0, _, y1 in boxes:
            bands = range(y0 // BAND, (y1 - 1) // BAND + 1)
            if quality < full_quality:
                self.rough.update(bands)
            elif boxes[0][2:] == img.size:
                self.rough.difference_update(bands)
        return self._pack(boxes, quality)

    def sharpen(self, full_quality):
        """One rough strip again in full quality; called while the screen is still."""
        if not self.rough:
            return None
        band = min(self.rough)
        self.rough.discard(band)
        w, h = self.img.size
        if band * BAND >= h:
            return None
        return self._pack([(0, band * BAND, w, min((band + 1) * BAND, h))], full_quality)

    def _pack(self, boxes, quality):
        heads, jpegs = b"", []
        area = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in boxes)
        shrink = quality < HALF_SIZE_BELOW and area > 0.2 * self.img.width * self.img.height
        for box in boxes:
            buf = io.BytesIO()
            part = self.img.crop(box)
            if shrink:  # the phone stretches it back; sharpen() repairs it once things stop moving
                part = part.reduce(2)
            part.save(buf, "JPEG", quality=max(MIN_QUALITY, int(quality)))
            jpegs.append(buf.getvalue())
            heads += struct.pack("<HHHHI", box[0], box[1], box[2] - box[0], box[3] - box[1],
                                 len(jpegs[-1]))
        return struct.pack("<HHB", *self.img.size, len(boxes)) + heads + b"".join(jpegs)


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


def frame_header(has_image, cur):
    flags = (4 if has_image else 0) | (2 if cur else 0)
    cx, cy = cur if cur else (0, 0)
    return struct.pack("<BHH", flags, cx, cy)


# --------------------------------------------------------------------------- input
KEY_ALIASES = {
    "win": "cmd", "super": "cmd", "meta": "cmd", "command": "cmd", "option": "alt",
    "control": "ctrl", "escape": "esc", "return": "enter", "pgup": "page_up",
    "pgdn": "page_down", "pageup": "page_up", "pagedown": "page_down", "del": "delete",
    "prtsc": "print_screen", "ins": "insert",
}
BUTTONS = wayland.BUTTONS if WAYLAND else {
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
        btn = BUTTONS.get(msg.get("b"), BUTTONS["left"])
        if "x" in msg:
            mouse.position = abs_point(mon, msg["x"], msg["y"])
        (mouse.press if t == "down" else mouse.release)(btn)
    elif t == "click":
        btn = BUTTONS.get(msg.get("b"), BUTTONS["left"])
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



class Client:
    def __init__(self):
        self.mon_idx = 1
        self.fps = 15
        self.scale = 0.6
        self.quality = 60
        self.force = True
        self.link = Link()
        self.paused = False  # the phone shows the terminal: do not send pictures
        self.held = set()  # mouse buttons this phone is holding down

    def configure(self, msg):
        if "fps" in msg:
            self.fps = min(max(float(msg["fps"]), 1), 30)
        if "scale" in msg:
            self.scale = min(max(float(msg["scale"]), 0.2), 1.0)
        if "quality" in msg:
            self.quality = min(max(int(msg["quality"]), 10), 95)
        if "monitor" in msg:
            self.mon_idx = int(msg["monitor"])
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
    loop = asyncio.get_running_loop()
    last_cur, next_frame, last_change = "none", 0.0, 0.0
    enc, link, quality = Encoder(), cl.link, 50  # quality follows the speed of the connection
    shown, waiting = None, None  # session the phone knows about, last "please wait" text
    while not ws.closed:
        if cl.paused:
            await asyncio.sleep(0.1)
            continue
        mons = monitors()
        if not mons:  # Wayland: no permission yet, or the PC is locked
            if desktop.status != waiting:
                waiting, shown = desktop.status, None
                await ws.send_json({"t": "wait", "text": waiting})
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
            await ws.send_bytes(frame_header(False, cur))
            last_cur = cur
        if now >= next_frame and link.ready(now):
            next_frame = now + 1 / cl.fps
            force, cl.force = cl.force, False
            quality = min(max(quality, 5), cl.quality)
            data = await loop.run_in_executor(
                capture_pool, enc.update, cl.mon_idx, cl.scale, quality, cl.quality, force)
            if data:
                last_change = now
                cost = len(data) / link.speed  # seconds this update keeps the connection busy
                quality += -10 if cost > 0.08 else 3 if cost < 0.03 else 0
            elif force:
                cl.force = True  # nothing captured yet, keep asking
            elif not link.sent and now - last_change > 0.4:
                data = await loop.run_in_executor(capture_pool, enc.sharpen, cl.quality)
            if data:
                link.on_send(len(data))
                await ws.send_bytes(frame_header(True, cur) + data)
        await asyncio.sleep(1 / 60)


async def run_stream(ws, cl):
    try:
        await stream(ws, cl)
    except (ConnectionError, asyncio.CancelledError):
        pass
    except Exception as exc:  # never leave the phone on a silent black screen
        print(f"[stream] {type(exc).__name__}: {exc}")
        await ws.close()


async def ws_authed(ws):
    """The key comes as the first message, so it never shows up in URLs or proxy logs."""
    try:
        msg = await ws.receive_json(timeout=10)
        return msg.get("t") == "auth" and authed(str(msg.get("k", "")))
    except (TypeError, ValueError, AttributeError, asyncio.TimeoutError):
        return False


async def open_ws(request):
    """The WebSocket and the phone's address; the socket is already closed if the key was wrong."""
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20, compress=False)
    await ws.prepare(request)
    peer = (request.headers.get("CF-Connecting-IP") or request.headers.get("X-Forwarded-For")
            or request.remote)
    if not await ws_authed(ws):
        print(f"[!] Rejected a connection with a wrong key from {peer}")
        await asyncio.sleep(1)
        await ws.close(code=4403, message=b"bad key")
    return ws, peer


async def term_handler(request):
    """The terminal has its own connection, so pictures never hold up typed commands."""
    global shell
    ws, peer = await open_ws(request)
    if ws.closed:
        return ws
    if not CONFIG["terminal"]:
        await ws.send_json({"t": "off"})
        await ws.close()
        return ws
    if not (shell and shell.alive):
        shell = terminal.Terminal()
    term = shell
    print(f"[+] Terminal opened from {peer}")
    CLIENTS.add(ws)
    try:
        await term.attach(ws)
        first = True
        async for m in ws:
            if m.type != WSMsgType.TEXT:
                continue
            try:
                msg = json.loads(m.data)
                t = msg.get("t")
                if t == "in":
                    term.write(str(msg["s"]))
                elif t == "ack":
                    term.shown(ws, int(msg["n"]))
                elif t == "size":
                    term.resize(msg["cols"], msg["rows"], redraw=first)
                    first = False
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
    finally:
        term.detach(ws)
        CLIENTS.discard(ws)
        print(f"[-] Terminal closed ({peer})")
    return ws


async def ws_handler(request):
    ws, peer = await open_ws(request)
    if ws.closed:
        return ws
    print(f"[+] Phone connected from {peer}")
    CLIENTS.add(ws)
    await ws.send_json({"t": "features", "terminal": CONFIG["terminal"]})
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
            if t == "ack":
                cl.link.on_ack()
            elif t == "ping":
                await ws.send_json({"t": "pong", "ts": msg.get("ts")})
            elif t == "cfg":
                cl.configure(msg)
            elif t == "pause":
                cl.paused = bool(msg.get("on"))
                cl.force = True
            elif CONFIG["view_only"]:
                continue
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
        CLIENTS.discard(ws)
        for b in cl.held:  # connection lost in the middle of a drag: let go of the button
            loop.run_in_executor(input_pool, safe_input, {"t": "up", "b": b}, None)
        print(f"[-] Phone disconnected ({peer})")
    return ws


def unique_path(folder, name):
    name = Path(name.replace("\\", "/")).name.strip() or "file"
    dest = folder / name
    stem, suffix, n = dest.stem, dest.suffix, 1
    while dest.exists():
        dest = folder / f"{stem} ({n}){suffix}"
        n += 1
    return dest


async def upload_handler(request):
    if not authed(request.headers.get("X-Token", "")) or CONFIG["view_only"]:
        return web.json_response({"error": "forbidden"}, status=403)
    folder = CONFIG["upload_dir"]
    folder.mkdir(parents=True, exist_ok=True)
    reader = await request.multipart()
    saved = []
    while True:
        part = await reader.next()
        if part is None:
            break
        if not part.filename:
            continue
        dest = unique_path(folder, part.filename)
        with open(dest, "wb") as fh:
            while True:
                chunk = await part.read_chunk(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
        saved.append(dest.name)
        print(f"[upload] saved {dest}")
    return web.json_response({"saved": saved, "dir": str(folder)})


async def fast_handler(request):
    """Address of the low-ping route, for a page that was opened through the permanent link."""
    if not authed(request.headers.get("X-Token", "")):
        await asyncio.sleep(1)
        return web.json_response({"error": "forbidden"}, status=403)
    return web.json_response({"url": tunnel.fast_url if tunnel else None})


async def index_handler(request):
    return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


async def no_stale_files(request, response):
    if request.path.startswith("/static"):  # phones must not keep running an old app.js
        vendor = request.path.startswith("/static/vendor")  # big, and only changes with its ?v=
        response.headers["Cache-Control"] = "max-age=31536000" if vendor else "no-cache"


async def on_shutdown(app):
    for ws in list(CLIENTS):
        await ws.close()
    if shell:
        shell.close()


def make_app():
    app = web.Application(client_max_size=1 << 20)
    app.router.add_get("/", index_handler)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/term", term_handler)
    app.router.add_get("/api/fast", fast_handler)
    app.router.add_post("/upload", upload_handler)
    app.router.add_static("/static", STATIC)
    app.on_response_prepare.append(no_stale_files)
    app.on_shutdown.append(on_shutdown)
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


def save_key(key):
    """Writes the key into .env (created from .env.example when missing), keeping all other lines."""
    source = ENV_FILE if ENV_FILE.exists() else ENV_EXAMPLE
    text = source.read_text(encoding="utf-8-sig") if source.exists() else ""
    line = f"PHONEDESK_KEY={key}"
    text, found = re.subn(r"(?m)^[ \t]*PHONEDESK_KEY[ \t]*=.*$", line, text, count=1)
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
        save_key(key)
        OLD_TOKEN_FILE.unlink(missing_ok=True)
    if not re.fullmatch(r"[A-Za-z0-9_-]{12,}", key):
        sys.exit("[!] PHONEDESK_KEY needs at least 12 letters, digits, - or _ "
                 "(leave it empty to get a random one)")
    return key


def show_link(title, base):
    if not sys.stdout.isatty():  # running as a service: the key must not end up in the system log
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
        threading.Thread(target=self._run_cloudflare, daemon=True, name="cloudflare").start()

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
        self.fast_url = url
        print("[ok] Fast route is up", flush=True)
        self.funnel_known.wait(30)
        if not self.funnel_ok:
            show_link("From ANY network, no app needed (link changes on every start):", url)

    def stop(self):
        self.stopping = True
        for proc in self.procs.values():
            proc.terminate()


def main():
    global desktop, mouse, tunnel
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
    args = ap.parse_args()

    CONFIG["token"] = load_key(env, args.new_key)
    CONFIG["name"] = env.get("PHONEDESK_NAME") or CONFIG["name"]
    CONFIG["view_only"] = args.view_only
    CONFIG["terminal"] = args.terminal and terminal.AVAILABLE and not args.view_only
    if args.upload_dir:
        CONFIG["upload_dir"] = Path(args.upload_dir).expanduser()

    if port_in_use(args.host, args.port):
        print(f"PhoneDesk (or another program) is already running on port {args.port}.")
        show_link("On the same Wi-Fi:", f"http://{lan_ip()}:{args.port}")
        if args.remote and (link := funnel_link()):
            show_link("From ANY network, no app needed (always the same link):", link)
        sys.exit(1)
    if args.remote and not (shutil.which("cloudflared") or shutil.which("tailscale")):
        sys.exit("[!] --remote needs tailscale or cloudflared on this PC")

    print("PhoneDesk is starting" + (" (VIEW ONLY)" if args.view_only else ""))
    if WAYLAND:
        desktop = mouse = wayland.WaylandDesktop(PORTAL_TOKEN_FILE, stay_awake=not args.allow_sleep)
        desktop.first_result.wait(20)
    show_link("On the same Wi-Fi:", f"http://{lan_ip()}:{args.port}")
    if not args.remote and (ts := tailscale_ip()):
        show_link("From ANY network, with Tailscale on the phone (always the same link):",
                  f"http://{ts}:{args.port}")
    print(" Keep the links private: anyone with them can control this PC.")
    print(" Press Ctrl+C to stop.\n", flush=True)
    if hasattr(signal, "SIGHUP"):  # terminal window closed: stop cleanly, do not leave tunnels behind
        signal.signal(signal.SIGHUP, signal.default_int_handler)
    tunnel = Tunnel(args.port) if args.remote else None
    try:
        web.run_app(make_app(), host=args.host, port=args.port, print=None)
    finally:
        if tunnel:
            tunnel.stop()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""PhoneDesk - see and control your PC from your phone's browser.

Run this on the PC, open the printed link (or scan the QR code) on your phone.
Both devices must be on the same Wi-Fi / network (or use Tailscale/ZeroTier
for access from anywhere).
"""
import argparse
import asyncio
import io
import json
import os
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aiohttp import WSMsgType, web
import mss
from PIL import Image

try:
    from pynput.keyboard import Controller as KeyboardController
    from pynput.keyboard import Key, KeyCode
    from pynput.mouse import Button
    from pynput.mouse import Controller as MouseController
except Exception as exc:  # no display, Wayland without X, missing permission...
    print(f"[!] Could not start the input controller (pynput): {exc}")
    print("    On Linux you need an X11 session (Wayland is not supported).")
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
TOKEN_FILE = BASE / ".token"

if sys.platform.startswith("win"):
    PLATFORM = "win"
elif sys.platform == "darwin":
    PLATFORM = "mac"
else:
    PLATFORM = "linux"

mouse = MouseController()

# Capture runs in worker threads; mss objects must stay in the thread that made them.
_tls = threading.local()
capture_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="capture")
# One input thread keeps mouse/keyboard events in the order they arrived.
input_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="input")

CONFIG = {"token": "", "view_only": False, "upload_dir": Path.home() / "Downloads" / "PhoneDesk"}
CLIENTS = set()


# --------------------------------------------------------------------------- capture
def _sct():
    sct = getattr(_tls, "sct", None)
    if sct is None:
        sct = _tls.sct = (getattr(mss, "MSS", None) or mss.mss)()
    return sct


def monitors():
    """mss monitor list; index 0 is all screens combined, 1.. are single screens."""
    return [dict(m) for m in _sct().monitors]


def capture(mon_idx, last_crc, force, scale, quality):
    sct = _sct()
    mons = sct.monitors
    mon = mons[mon_idx] if 0 <= mon_idx < len(mons) else mons[1]
    shot = sct.grab(mon)
    raw = shot.bgra
    crc = zlib.crc32(raw)
    if crc == last_crc and not force:
        return crc, None  # screen unchanged: send nothing
    img = Image.frombytes("RGB", shot.size, raw, "raw", "BGRX")
    if scale < 0.999:
        size = (max(1, int(shot.width * scale)), max(1, int(shot.height * scale)))
        img = img.resize(size, Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=int(quality))
    return crc, buf.getvalue()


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
    flags = (1 if has_image else 0) | (2 if cur else 0)
    cx, cy = cur if cur else (0, 0)
    return struct.pack("<BHH", flags, cx, cy)


# --------------------------------------------------------------------------- input
KEY_ALIASES = {
    "win": "cmd", "super": "cmd", "meta": "cmd", "command": "cmd", "option": "alt",
    "control": "ctrl", "escape": "esc", "return": "enter", "pgup": "page_up",
    "pgdn": "page_down", "pageup": "page_up", "pagedown": "page_down", "del": "delete",
    "prtsc": "print_screen", "ins": "insert",
}
BUTTONS = {"left": Button.left, "right": Button.right, "middle": Button.middle}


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
    if _kb is None:
        _kb = XTestKeyboard() if PLATFORM == "linux" else PynputKeyboard()
    return _kb


def tap_key(name):
    kb().down(name)
    kb().up(name)


def press_combo(names):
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
    if PLATFORM == "win":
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
        btn = BUTTONS.get(msg.get("b", "left"), Button.left)
        if "x" in msg:
            mouse.position = abs_point(mon, msg["x"], msg["y"])
        (mouse.press if t == "down" else mouse.release)(btn)
    elif t == "click":
        btn = BUTTONS.get(msg.get("b", "left"), Button.left)
        if "x" in msg:
            mouse.position = abs_point(mon, msg["x"], msg["y"])
        mods = [str(m) for m in msg.get("mods", [])]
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
        self.mon = monitors()[1]
        self.fps = 15
        self.scale = 0.6
        self.quality = 60
        self.force = True
        self.ready = asyncio.Event()
        self.ready.set()
        self.sent_at = 0.0

    def configure(self, msg):
        if "fps" in msg:
            self.fps = min(max(float(msg["fps"]), 1), 30)
        if "scale" in msg:
            self.scale = min(max(float(msg["scale"]), 0.2), 1.0)
        if "quality" in msg:
            self.quality = min(max(int(msg["quality"]), 10), 95)
        if "monitor" in msg:
            mons = monitors()
            idx = int(msg["monitor"])
            self.mon_idx = idx if 0 <= idx < len(mons) else 1
            self.mon = mons[self.mon_idx]
        self.force = True


async def stream(ws, cl):
    loop = asyncio.get_running_loop()
    last_crc, last_cur, next_frame = None, "none", 0.0
    while not ws.closed:
        now = time.perf_counter()
        cur = cursor_on(cl.mon)
        if cur != last_cur:  # tiny cursor-only update, sent even between frames
            await ws.send_bytes(frame_header(False, cur))
            last_cur = cur
        if not cl.ready.is_set() and now - cl.sent_at > 3:
            cl.ready.set()  # phone never acknowledged; don't stall forever
        if cl.ready.is_set() and now >= next_frame:
            next_frame = now + 1 / cl.fps
            force, cl.force = cl.force, False
            crc, jpeg = await loop.run_in_executor(
                capture_pool, capture, cl.mon_idx, last_crc, force, cl.scale, cl.quality)
            if jpeg is not None:
                last_crc = crc
                cl.ready.clear()  # wait for the phone to draw it before the next one
                cl.sent_at = time.perf_counter()
                await ws.send_bytes(frame_header(True, cur) + jpeg)
        await asyncio.sleep(1 / 40)


async def ws_handler(request):
    if not authed(request.query.get("k", "")):
        return web.Response(status=403, text="bad key")
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20)
    await ws.prepare(request)
    peer = request.remote
    print(f"[+] Phone connected from {peer}")
    CLIENTS.add(ws)
    cl = Client()
    loop = asyncio.get_running_loop()
    mons = monitors()
    await ws.send_json({
        "t": "hello", "platform": PLATFORM, "host": socket.gethostname(),
        "viewOnly": CONFIG["view_only"], "clipboard": pyperclip is not None,
        "monitors": [{"i": i, "w": m["width"], "h": m["height"]} for i, m in enumerate(mons)],
    })
    task = asyncio.create_task(stream(ws, cl))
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
                cl.ready.set()
            elif t == "ping":
                await ws.send_json({"t": "pong", "ts": msg.get("ts")})
            elif t == "cfg":
                cl.configure(msg)
            elif t == "clip_get":
                text = ""
                if pyperclip:
                    try:
                        text = pyperclip.paste()
                    except Exception as exc:
                        text = f"(clipboard error: {exc})"
                await ws.send_json({"t": "clip", "text": text})
            elif t == "clip_set" and pyperclip and not CONFIG["view_only"]:
                try:
                    pyperclip.copy(str(msg.get("text", "")))
                except Exception as exc:
                    print(f"[clipboard] {exc}")
            elif not CONFIG["view_only"]:
                loop.run_in_executor(input_pool, safe_input, msg, cl.mon)
    finally:
        task.cancel()
        CLIENTS.discard(ws)
        print(f"[-] Phone disconnected ({peer})")
    return ws


async def check_handler(request):
    ok = authed(request.query.get("k", ""))
    return web.json_response({"ok": ok}, status=200 if ok else 403)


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


async def index_handler(request):
    return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


async def on_shutdown(app):
    for ws in list(CLIENTS):
        await ws.close()


def make_app():
    app = web.Application(client_max_size=1 << 20)
    app.router.add_get("/", index_handler)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/api/check", check_handler)
    app.router.add_post("/upload", upload_handler)
    app.router.add_static("/static", STATIC)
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


def load_token(renew):
    if not renew and TOKEN_FILE.exists():
        tok = TOKEN_FILE.read_text().strip()
        if tok:
            return tok
    tok = secrets.token_urlsafe(12)
    TOKEN_FILE.write_text(tok)
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except OSError:
        pass
    return tok


def main():
    ap = argparse.ArgumentParser(description="Control this PC from your phone's browser.")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="0.0.0.0", help="address to listen on (default: all)")
    ap.add_argument("--view-only", action="store_true", help="phone can watch but not control")
    ap.add_argument("--new-key", action="store_true", help="make a new access key (old links stop working)")
    ap.add_argument("--upload-dir", help="where files sent from the phone are saved")
    args = ap.parse_args()

    CONFIG["token"] = load_token(args.new_key)
    CONFIG["view_only"] = args.view_only
    if args.upload_dir:
        CONFIG["upload_dir"] = Path(args.upload_dir).expanduser()

    if os.environ.get("XDG_SESSION_TYPE") == "wayland":
        print("[!] Wayland session detected: screen capture/control may not work. Log in with an X11 session.")

    url = f"http://{lan_ip()}:{args.port}/?k={CONFIG['token']}"
    print("=" * 60)
    print(" PhoneDesk is running" + ("  (VIEW ONLY)" if args.view_only else ""))
    print(f" Open on your phone (same Wi-Fi):\n   {url}")
    print("=" * 60)
    if qrcode:
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.print_ascii(invert=True)
    print(" Keep the link private: anyone with it can control this PC.")
    print(" Press Ctrl+C to stop.\n")
    web.run_app(make_app(), host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()

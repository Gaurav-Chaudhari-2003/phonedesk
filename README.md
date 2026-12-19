<div align="center">

# PhoneDesk 📱➜🖥️

**Use your PC from your phone's browser. From anywhere, with nothing to install on the phone.**

[![Tests](https://github.com/Gaurav-Chaudhari-2003/phonedesk/actions/workflows/test.yml/badge.svg)](https://github.com/Gaurav-Chaudhari-2003/phonedesk/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)
![Linux | Windows | macOS](https://img.shields.io/badge/PC-Linux%20%7C%20Windows%20%7C%20macOS-555)
![Idle CPU 0%](https://img.shields.io/badge/idle%20CPU-0%25-2ea44f)
[![Sponsor](https://img.shields.io/badge/sponsor-%E2%9D%A4-ea4aaa)](https://github.com/sponsors/Gaurav-Chaudhari-2003)

**English** | [Hinglish](README.hi.md) | [Website](https://gaurav-chaudhari-2003.github.io/phonedesk/)

<img src="docs/screenshot-main.jpg" alt="A PC desktop shown on a phone held sideways, with the PhoneDesk buttons on the right" width="760">

</div>

Fix a bug from the train, start a build from the sofa, grab a file you forgot, or use your phone as the PC's webcam.
PhoneDesk shows your PC's screen live on your phone and lets you control it: mouse, keyboard, terminal, files, sound,
microphone and camera. One script sets it up, and after that it starts by itself with the PC.

## Why PhoneDesk

- **Nothing on the phone.** Open a link in the browser. Optionally add it to the Home screen.
- **Light on your PC.** 0 % CPU when no phone is connected, about 1 % of one core while you look at a still screen, and
  lower priority than your own programs. [Measurements](#performance).
- **Works on any network.** Same Wi-Fi, mobile data or another Wi-Fi, without opening ports on your router.
- **Safe by default.** A secret key in the link, and every new phone has to be allowed on the PC once.
- **Sharp and fast.** Only changed areas are sent, text stays as sharp as on the PC, moving areas become real video, and
  it adapts to slow connections.
- **Open source**, plain Python and JavaScript, no build step, no account, no cloud service of ours.

## Features

<img src="docs/screenshot-panels.jpg" alt="The PC panel with status and media controls, the Tools panel with files and clipboard, and the Settings panel" width="100%">

| | |
|---|---|
| 🖱️ **Control** | Trackpad or direct touch, right click, drag, scroll, pinch to zoom, all keys and shortcuts |
| 💻 **Terminal** | Real shell in tabs, readable without zooming, keeps running when the phone disconnects (Linux, macOS) |
| 📁 **Files** | Send files or whole folders from the phone into any folder, download files or **a whole folder as zip** |
| 📤 **Share ➜ PhoneDesk** | Share photos, files or text from any phone app straight to the PC |
| 📋 **Clipboard** | Copy and paste between phone and PC |
| 🔊 **Sound** | Hear the PC's sound on the phone |
| 🎤 **Phone as microphone** | The phone's microphone becomes a microphone on the PC, for calls and recordings (Linux) |
| 📷 **Phone as webcam** | The phone's camera shows up as a camera on the PC, front or back (Linux) |
| ⏯️ **Media controls** | Play, pause, next, volume, and what is playing |
| ⚡ **PC panel** | CPU, memory, temperature, battery, network and disk speed, what PhoneDesk itself uses, open apps, lock, restart, shut down, your own buttons |
| 🔋 **Power saving** | Screen capture off while nobody watches, unused phones disconnected, low priority |
| ⚙️ **Settings** | Every option in one place on the phone, including the PC's settings |

## Quick start

**1. Get it**

```
git clone https://github.com/Gaurav-Chaudhari-2003/phonedesk.git
cd phonedesk
```

**2. Run it once**

- **Linux / macOS:** `./start.sh`
- **Windows:** double-click `start-windows.bat`

The first run sets up everything and asks only yes/no questions:

1. Installs what is missing: Python, and on Linux GStreamer and the Wayland parts (asks for your password once).
2. Installs PhoneDesk's Python packages into a private `.venv` folder.
3. Asks if you want a link that works **from any network**, and downloads `cloudflared` for it.
4. Asks if PhoneDesk should **start by itself** after every login.

**3. Open the link on your phone**

The terminal shows a link and a QR code. Scan it with your phone. The first phone is allowed automatically.

On Linux with Wayland, the PC asks once for permission: pick the screen, turn on **Allow Remote Interaction** and press
**Share**. That's it. From now on PhoneDesk starts with the PC, and `./start.sh` shows your link again whenever you need it.

> [!WARNING]
> The link contains a secret key. Never share it or show it in screenshots. To replace it: `./start.sh --new-key`, then
> `./autostart.sh restart`. Old links stop working.

## Performance

Measured on a 2018 laptop (Intel Core i5-8265U, 4 cores / 8 threads, 1366 × 768 screen) with one phone. CPU in % of
**one core**; the whole processor has eight.

| What happens | CPU | Data to the phone |
|---|---|---|
| **No phone connected** | **0 %**, screen capture off | 0 |
| Phone connected, screen still | 1 % | 0 |
| Typing | 16–19 % | 20 KB/s |
| Video playing in a window | 70–87 % | 750 KB/s |
| Whole screen moving | about 90 % | 930 KB/s |
| Terminal | under 5 % | 5 KB/s |
| Sound / microphone / camera | 7 % / 6 % / 15 % | |

Memory: about 135 MB. Mobile data: 20–70 MB per hour of office work.
Full details, the method and how to measure it yourself: [RESOURCES.md](RESOURCES.md).

## Using it

| | 🖱️ Trackpad mode (default) | 👆 Direct touch mode |
|---|---|---|
| Tap | Left click at the pointer | Click where you tap |
| Move one finger | Move the pointer | Scroll |
| Press and hold, then move | Drag | Drag |
| Two-finger tap | Right click | Right click |
| Move two fingers | Scroll | Pan |
| Pinch | Zoom | Zoom |

The page is shown sideways, with five buttons in a strip on the right: **Keyboard**, **Keys** (Ctrl, Alt, F-keys,
shortcuts), **Zoom**, **Terminal** and **Menu**. The menu has three tabs: **PC** (status, network speed, media, power,
apps), **Tools** (files, clipboard, sound, microphone, camera) and **Settings**. At the top of the strip, **›** hides it
and the small 🖱️ / 👆 icon switches between trackpad and direct touch.

**Share from other apps:** open the *any network* link in Chrome, choose **Install app** or **Add to Home screen**, and
PhoneDesk appears in the phone's Share menu. Shared files are saved on the PC, shared text lands in the clipboard box.

**Microphone and camera** need the *any network* link (https), because browsers allow them only on secure pages. Then pick
"Phone microphone (PhoneDesk)" or "Phone camera (PhoneDesk)" in your PC app. Apps that use PipeWire see the camera
(for example OBS; browsers may need PipeWire camera support turned on). While the phone's microphone is on, it is
the PC's default microphone, so every app hears it.

**Your own buttons:** **PC ➜ ＋ Add** runs any command on the PC with one tap.

### Phones that may connect

The first phone that opens the link is allowed automatically. Any other phone waits until you press **Allow** in the
notification on the PC, or on a phone that is already connected. Allow it only if it shows the same 4-digit code.
**Menu ➜ Settings ➜ Phones that may connect** lists and removes them. On the PC:

```
.venv/bin/python server.py --devices        # list the phones
.venv/bin/python server.py --allow 1234     # allow the waiting phone with this code
.venv/bin/python server.py --remove ID      # remove one, or "all"
```

## Access from any network

`./start.sh` offers this on the first run. Later: `./start.sh --setup`.

| Installed on the PC | Result |
|---|---|
| `cloudflared` (downloaded by `./start.sh`) | Works everywhere, the link changes when PhoneDesk restarts |
| plus [Tailscale](https://tailscale.com) with Funnel turned on | **A link that never changes**, still with the fast Cloudflare route |

The phone needs no app in either case. Traffic is encrypted with HTTPS. While the link is on, PhoneDesk is reachable from
the internet and protected by the secret key and the list of allowed phones.

## Settings

Most settings can be changed on the phone under **Settings**, the PC's own ones included. They are stored in `.env`
(created from [`.env.example`](.env.example) on the first run), which you can also edit by hand; restart PhoneDesk then.

| Setting | Meaning | Default | On the phone |
|---|---|---|---|
| `PHONEDESK_IDLE_MINUTES` | Disconnect a phone not used for this long: 0 (never), 5, 15, 30, 60 or 120 | `30` | ✅ |
| `PHONEDESK_LOW_PRIORITY` | Other programs on the PC come first | `true` | ✅ |
| `PHONEDESK_TERMINAL` | The phone can open a terminal | `true` | ✅ |
| `PHONEDESK_NOTIFY` | Notification on the PC when a phone connects | `true` | ✅ |
| `PHONEDESK_ALLOW_SLEEP` | Let the PC lock and sleep by itself (Wayland ends remote control when it locks) | `false` | ✅ |
| `PHONEDESK_REMOTE` | Link for any network (`--remote`) | `false` | |
| `PHONEDESK_VIEW_ONLY` | The phone can watch but not control (`--view-only`) | `false` | |
| `PHONEDESK_UPLOAD_DIR` | Where files from the phone go | `~/Downloads/PhoneDesk` | |
| `PHONEDESK_FILES_DIR` | The phone can browse this folder; hidden files never | home folder | |
| `PHONEDESK_NAME`, `_HOST`, `_PORT`, `_KEY` | Name, address, port (`8765`) and secret key | | |

Command line options win over `.env`: `--no-remote` turns a setting off for one run. All options: `python server.py --help`.

**Start by itself:** `./autostart.sh install | status | restart | logs | remove`. After a reboot someone has to log in on the
PC once, because without a desktop session there is no screen to share.

## Requirements and status

- **PC:** Linux (Wayland or X11), Windows 10/11 or macOS; 64-bit dual core, 300 MB free memory, Python 3.10+ (installed by
  the setup if missing).
- **Phone:** a current Chrome, Edge, Firefox, Samsung Internet or Safari. Microphone, camera and Share work best in Chrome.

> **Status:** developed and used daily on Ubuntu 26.04 with GNOME on Wayland. Windows and macOS pass the automated tests,
> but have not been tried on real machines yet. Reports and fixes are very welcome.

### Known limits

- Sound, smooth video, phone microphone and phone camera need Linux on the PC.
- A PC that is off or asleep cannot be switched on from the phone. On Wayland the PC does not lock or sleep by itself while
  PhoneDesk runs, unless you allow it in Settings.
- Wayland: GNOME never shares its lock screen. When the PC is locked, the phone shows an **Unlock** button for the PC's
  password instead. It needs the *any network* (https) link. After 5 wrong passwords it waits 5 minutes.
- Linux laptops sleep when the lid is closed. To stay reachable with a closed lid while charging, put `[Login]` and, on the
  next line, `HandleLidSwitchExternalPower=ignore` into `/etc/systemd/logind.conf.d/50-phonedesk-lid.conf`. Then run
  `sudo systemctl reload systemd-logind`.
- Wayland: characters that are not on the keyboard layout (Hindi, emoji) are pasted with Ctrl+V, which most terminals
  ignore.
- Windows: the lock screen and Ctrl+Alt+Del cannot be controlled.
- macOS: allow **Screen Recording** and **Accessibility** for your terminal in System Settings ➜ Privacy & Security.

### Troubleshooting

| Problem | Fix |
|---|---|
| The phone shows "Waiting for the PC" | Press **Allow** in the notification on the PC, or run `server.py --allow CODE` |
| Black picture on Wayland | Run `./autostart.sh restart` and accept the screen-sharing dialog on the PC |
| "This needs the https link" | Microphone, camera and Share need the *any network* link; browsers block them on the Wi-Fi link |
| Lost the link | Run `./start.sh` |
| Anything else | `./autostart.sh logs`, then [open an issue](https://github.com/Gaurav-Chaudhari-2003/phonedesk/issues) |

## How it works

```mermaid
flowchart LR
  phone["📱 Phone browser<br/>plain HTML + JS"]
  server["server.py<br/>aiohttp"]
  screen["Screen and input<br/>Wayland portal + PipeWire,<br/>or mss + pynput"]
  media["media.py<br/>GStreamer"]
  phone -- "touches, keys, files" --> server
  server -- "changed areas: JPEG, WebP, VP8 video, Opus sound" --> phone
  server <--> screen
  phone -- "microphone, camera" --> media
  media -- "virtual microphone and camera" --> pc["PC apps"]
```

- [`server.py`](server.py) compares the screen with the last picture and sends only the changed areas over a WebSocket.
  The phone acknowledges every update, so the server knows how much the connection carries and never sends more.
- [`wayland.py`](wayland.py) uses the RemoteDesktop portal and PipeWire, and only while a phone watches.
- [`media.py`](media.py) encodes video and sound and creates the virtual microphone and camera; [`pc.py`](pc.py) does
  status, power, apps and media keys; [`terminal.py`](terminal.py) runs the shell, drawn with
  [xterm.js](https://xtermjs.org); [`devices.py`](devices.py) keeps the allowed phones.
- [`static/`](static/) is the phone side, without a build step.

## PhoneDesk Pro (waitlist)

PhoneDesk stays free. We're considering a small paid add-on: a permanent link with zero setup, no Tailscale or
Cloudflare needed. Want it? [Join the waitlist](https://github.com/Gaurav-Chaudhari-2003/phonedesk/discussions/1) with a 👍.

## Sponsors

PhoneDesk is free and built in my spare time. [Sponsors](https://github.com/sponsors/Gaurav-Chaudhari-2003) keep it free
for everyone and pay for testing on more systems.

<!-- sponsors -->
**Be the first sponsor!** From $5 a month your name appears here, from $50 a month your company's logo.
<!-- /sponsors -->

<a href="https://github.com/sponsors/Gaurav-Chaudhari-2003"><img src="https://img.shields.io/badge/Sponsor%20PhoneDesk-%E2%9D%A4-ea4aaa?style=for-the-badge" alt="Sponsor PhoneDesk"></a>

## Contributing

Bug reports, tests on Windows and macOS, and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).
If PhoneDesk saves you time, you can [sponsor its development](https://github.com/sponsors/Gaurav-Chaudhari-2003) ❤️.
Found a security problem? Please read [SECURITY.md](SECURITY.md) instead of opening a public issue.

## License

[MIT](LICENSE)

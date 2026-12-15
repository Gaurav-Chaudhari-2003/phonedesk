# PhoneDesk 📱➜🖥️

**English** | [Hinglish](README.hi.md)

See your PC's screen live on your phone and control it from there: mouse, keyboard, shortcuts, clipboard, files and sound.
Nothing to install on the phone, it all runs in the browser.

- Works on the same Wi-Fi, or from any network with `--remote`
- A new phone has to be **allowed on the PC** once; having the link is not enough
- Text as sharp as on the PC, and real video while something moves
- Sideways by default, with the buttons in a strip on the right that can be pinned or hidden
- Trackpad and direct touch modes, pinch to zoom
- A real terminal on the phone, readable without zooming (Linux and macOS)
- One tap to open an app, run your own command, or lock, sleep, restart and shut down the PC; shows CPU, memory,
  temperature and battery
- Can start by itself after login (Linux)
- Sends only the parts of the screen that change and adapts to the connection, so it stays usable on slow networks
- Linux (Wayland and X11), Windows and macOS

> **Status:** developed and tested on Ubuntu 26.04 with GNOME on Wayland. The Windows and macOS code has not been
> tested on real machines yet. Reports and fixes are welcome.

## System requirements

A 64-bit dual-core PC with 300 MB of free memory runs it. With one phone connected and a still screen PhoneDesk uses about
1–2 % of one CPU core and sends nothing; typing costs about 7 % and 20 KB/s, a fully moving screen up to 63 % of one core
and 1 MB/s, less on slower connections. Office work over mobile data uses about 20–70 MB per hour.
Details and measurements: [RESOURCES.md](RESOURCES.md).

## Quick start

You need **Python 3.10+** on the PC. On Windows, tick *"Add Python to PATH"* in the installer.

```
git clone https://github.com/Gaurav-Chaudhari-2003/phonedesk.git
cd phonedesk
```

- **Linux / macOS:** run `./start.sh`
- **Windows:** double-click `start-windows.bat`

The first start installs the Python packages into a local `.venv`. The terminal then shows a **link and a QR code**: scan
it with a phone on the same Wi-Fi. If Windows Firewall asks, allow access on **private networks**.

> [!WARNING]
> The link contains a secret key. Never share it or show it in screenshots. To replace it, start with `--new-key`; old
> links stop working.
>
> The same Wi-Fi link uses plain HTTP, which is not encrypted. Use it only on networks you trust.

### Phones that may connect

The **first phone** that opens the link is allowed automatically, so open it right after the setup. Every other phone has
to wait: the PC shows a notification with **Allow** and **Deny**, and phones that are already connected show the same
question. Allow it only if the new phone shows the same 4-digit code.

You can see and remove phones under **More ➜ Phones that may connect**, or on the PC:

```
.venv/bin/python server.py --devices         # list the phones
.venv/bin/python server.py --allow 1234      # allow the waiting phone that shows this code
.venv/bin/python server.py --remove ID       # remove one, or "all"
```

A phone is remembered per browser and per address: private tabs, a second browser, or the Wi-Fi link instead of the
internet link count as a new phone.

### Permissions

- **Linux, Wayland:** the first start opens a permission dialog on the PC. Pick the screen, turn on
  **Allow Remote Interaction** and press **Share**. The choice is remembered. If PhoneDesk reports that Wayland support is
  missing, install (Debian/Ubuntu):
  `sudo apt install python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-pipewire gstreamer1.0-gl`.
  Smooth video and sound also need `gstreamer1.0-plugins-good gstreamer1.0-plugins-base`.
- **Linux, X11:** install `xclip` for clipboard support.
- **macOS:** allow **Screen Recording** and **Accessibility** for your terminal or Python in
  System Settings ➜ Privacy & Security.

## Using it

| | 🖱️ Trackpad mode (default) | 👆 Direct touch mode |
|---|---|---|
| Tap | Left click at the pointer | Click where you tap |
| Move one finger | Move the pointer | Scroll |
| Press and hold | | Right click |
| Press and hold, then move | Drag | Drag |
| Two-finger tap | Right click | Right click |
| Move two fingers | Scroll | Pan |
| Pinch | Zoom | Zoom |

The page is shown sideways, also when you hold the phone upright. The first tap switches to full screen. While you type on
an upright phone it turns back, because the keyboard leaves more room that way.

The buttons are in a strip on the right. **›** hides it and the small handle brings it back. With **📌** on, it stays
beside the picture; with 📌 off, it floats above the picture and hides itself when you touch the screen.

- **Trackpad / Touch:** switches between the two modes.
- **Keyboard:** opens the phone's keyboard; what you type is typed on the PC.
- **Keys:** Ctrl, Alt, Shift and Win (tap once for the next key, twice to lock), arrows, F1-F12, common shortcuts and
  media keys.
- **Zoom:** zooms in at the pointer, or back out.
- **Terminal:** opens a shell on the PC, see below.
- **PC:** CPU, memory, temperature and battery; the PC's sound on the phone; your own buttons; lock, sleep, restart and
  shut down; open an app.
- **More:** picture quality and FPS, screen selection, files in both directions, clipboard, allowed phones, full screen,
  and the switch for "always sideways".

**Your own buttons** run any command on the PC: **PC ➜ ＋ Add**. Hold a button down to delete it. They are stored in
`buttons.json`. Adding them needs the terminal to be turned on, as both can do the same things.

*Add to Home screen* in the browser menu gives you a full-screen,
app-like shortcut.

### Terminal

**Terminal** opens a shell that runs as your user on the PC, with extra keys for Ctrl, Esc, Tab and the arrows. Swipe to
scroll. **+** opens another terminal, up to six. Closing the panel or losing the connection does not stop running commands: open it again and you are back where
you were. `exit` ends the session, and so does stopping PhoneDesk; start long jobs with
`systemd-run --user <command>` if they must survive that.

The terminal also works while the PC's screen is locked. Turn it off with `PHONEDESK_TERMINAL=false`.

## Access from any network

```
./start.sh --remote
```

On Windows: `start-windows.bat --remote`. Open the link titled **"From ANY network, no app needed"** on the phone. The
phone needs no app, only the PC needs some one-time setup:

| Installed on the PC | Result |
|---|---|
| [Tailscale](https://tailscale.com) with Funnel enabled, and [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/) | A link that never changes, with low latency (recommended) |
| Only cloudflared | Works, but the link changes on every start |
| Only Tailscale with Funnel enabled | The link never changes, but latency can be higher |

If Funnel is not enabled for your Tailscale account yet, PhoneDesk prints the page where you can enable it.

With both installed, the phone opens the permanent Funnel link and the page then runs its live connection through a
nearby Cloudflare tunnel. If that tunnel fails, it falls back to Funnel and switches back later.

> [!WARNING]
> While PhoneDesk runs with `--remote`, it is **reachable from the internet** and protected only by the secret key and the list of allowed phones. Stop it
> with `Ctrl+C` when you are done. Traffic is encrypted with HTTPS, but passes through Cloudflare, which could
> technically read it. Do not forward a port on your router instead: that connection would not be encrypted.

If the connection is still slow, choose **More ➜ Data saver**. The picture may look blurry while things move; it sharpens
as soon as they stop.

## Start automatically (Linux)

```
./autostart.sh install
```

PhoneDesk then starts after every login and restarts if it crashes. Set `PHONEDESK_REMOTE=true` in `.env` to make the
link for any network available too. The other commands are `status`, `restart`, `logs` and `remove`; `./start.sh` shows
your link while the service runs.

After a reboot, someone has to **log in on the PC first**: without a desktop session there is no screen to share.
Automatic login (GNOME Settings ➜ System ➜ Users) avoids that, but then anyone who switches the PC on gets in without a
password.

## Settings

The first start creates `.env` from [`.env.example`](.env.example) with a random key. Edit `.env` and restart PhoneDesk to
apply changes. The file holds your secret key, so it is ignored by git.

| Setting | Command line | Meaning | Default |
|---|---|---|---|
| `PHONEDESK_KEY` | `--new-key` creates a new one | Secret key of the link, at least 12 characters | random |
| `PHONEDESK_NAME` | | Name shown on the phone | host name |
| `PHONEDESK_REMOTE` | `--remote` | Also make a link for any network | `false` |
| `PHONEDESK_HOST` | `--host` | Address to listen on | `0.0.0.0` |
| `PHONEDESK_PORT` | `--port` | Port to listen on | `8765` |
| `PHONEDESK_VIEW_ONLY` | `--view-only` | The phone can watch but not control | `false` |
| `PHONEDESK_TERMINAL` | `--terminal` | The phone can open a terminal | `true` |
| `PHONEDESK_NOTIFY` | | Notification on the PC when a phone connects | `true` |
| `PHONEDESK_ALLOW_SLEEP` | `--allow-sleep` | Let the PC lock and sleep by itself (Wayland) | `false` |
| `PHONEDESK_UPLOAD_DIR` | `--upload-dir` | Where files from the phone are saved | `~/Downloads/PhoneDesk` |
| `PHONEDESK_FILES_DIR` | | The phone can download files from here, hidden ones excluded | home folder |

Command line options win over `.env`. To turn a `true` setting off for one run, use the `--no-` form, for example
`--no-remote`.

## Known limits

- Sound and smooth video only work when the PC runs Linux. Elsewhere moving areas are sent as single pictures.
- A PC that is off or asleep cannot be switched on from the phone.
- **Linux, Wayland:**
  - The PC does **not lock or sleep by itself** while PhoneDesk runs, because GNOME ends remote control when the screen
    locks. Keep that in mind if other people can reach the PC. A locked PC has to be unlocked at the PC itself.
  - Characters that are not on the keyboard layout, such as Hindi or emoji, are pasted with Ctrl+V. This does not work in
    most terminals.
  - The phone shows its own pointer, not the movements of the PC's physical mouse.
- **Windows:** the lock screen and Ctrl+Alt+Del cannot be controlled. To control windows that run as administrator, start
  PhoneDesk as administrator too.

## How it works

- [`server.py`](server.py) is an [aiohttp](https://docs.aiohttp.org) server. It captures the screen, compares it with the
  last picture and sends the changed areas over a WebSocket: at once as JPEG, and as soon as they stop changing again as
  lossless WebP. The phone acknowledges every update; from that the
  server estimates the speed of the connection and never queues more than it can carry.
- [`wayland.py`](wayland.py) handles screen, input and clipboard on Wayland through the RemoteDesktop portal and PipeWire.
  Elsewhere, [mss](https://github.com/BoboTiG/python-mss) captures the screen, and
  [pynput](https://github.com/moses-palmer/pynput) or XTEST (X11) sends the input.
- [`media.py`](media.py) encodes large moving areas as VP8 video and the sound as Opus with GStreamer; the phone decodes
  them with WebCodecs.
- [`devices.py`](devices.py) keeps the list of allowed phones, [`pc.py`](pc.py) does status, power, apps and own buttons.
- [`terminal.py`](terminal.py) runs the shell in a pseudo-terminal; the phone draws it with
  [xterm.js](https://xtermjs.org) (MIT, included in `static/vendor`).
- [`static/`](static/) is the phone side: plain HTML, CSS and JavaScript without a build step.

## License

[MIT](LICENSE)

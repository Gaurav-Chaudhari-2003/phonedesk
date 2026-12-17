# Resource use and system requirements

**English** | Short summary in Hinglish: [README.hi.md](README.hi.md#performance)

PhoneDesk is built to stay out of the way: **when no phone is connected it does nothing**, and while you use it, other
programs on the PC come first.

## Test setup

- PC: HP ProBook 430 G6, Intel Core i5-8265U (4 cores, 8 threads, 2018), 7 GB RAM, Ubuntu 26.04, GNOME on Wayland
- Screen: 1366 × 768, picture setting **Balanced** (the default)
- Phone: Chrome on Android (emulated Pixel 7), smooth video (VP8) on, one phone connected
- Every value is the average over 15–30 seconds, repeated several times. **CPU is given in % of one core**: 100 % is one
  of the eight threads, or about 12 % of the whole processor.

The workloads (typing, a video, a fully moving screen) ran on a test copy of PhoneDesk with a made-up screen, so they can
be repeated exactly. The cost of that made-up screen is left out. On a busy PC the numbers vary by about ±15 %.

## When no phone is connected

| Part | CPU | Memory |
|---|---|---|
| PhoneDesk | **0 %** | about 135 MB |
| Screen capture | **off** (it stops 15 seconds after the last phone leaves) | – |
| `cloudflared`, only with the link for any network | 0.2–0.3 % | about 40 MB |
| `tailscale funnel`, only with the link for any network | about 0 % | about 20 MB |

The Tailscale service itself (`tailscaled`) runs anyway once Tailscale is installed and is not counted here.

What makes this possible:

- **The screen is only captured while a phone watches.** The Wayland screen-sharing session is closed when no phone is
  connected, and also while the only phone is put away (screen off, another app, or the terminal open).
- **Phones that are not used are disconnected** after 30 minutes (Settings ➜ Save the PC's power; 5 minutes to 2 hours,
  or never). Sound, microphone and camera count as use.
- **Low priority:** PhoneDesk runs at a lower priority, so when the CPU is busy your builds, tests and other programs get it
  first.

## While a phone is connected

| What happens on the PC | CPU (one core) | ≈ whole CPU | Data to the phone | Pictures per second |
|---|---|---|---|---|
| Screen still | 1 % | 0.1 % | 0 | 0 |
| Typing, small changes | 16–19 % | 2 % | 20 KB/s | 15 |
| Video playing in a 640 × 360 window | 70–87 % | 9–11 % | 750 KB/s | 16 |
| Whole screen moving (scrolling, full-screen video) | about 90 % | 11 % | 930 KB/s | 16 |
| Terminal with `top` refreshing twice a second | under 5 % | under 1 % | 5 KB/s | – |
| PC sound on the phone | 7 % | 1 % | up to 12 KB/s | – |
| Phone microphone used on the PC | about 6 % | under 1 % | – | – |
| Phone camera, while an app on the PC uses it | about 15 % | 2 % | – | – |


- **A still screen costs almost nothing.** Only areas that change are sent. After 2 seconds without changes, PhoneDesk
  checks the screen only 10 times a second.
- **The picture adapts to the connection.** PhoneDesk measures what the connection carries and never sends more. On a
  slower connection it sends fewer pictures, and so needs less CPU too: in earlier tests over a 2 Mbit/s connection a
  fully moving screen cost about 12 % of one core.
- **The desktop sends only as many frames as the phone shows.** GNOME is told the phone's frame rate, so it does not
  hand over frames that would be thrown away. Measured on the real GNOME with a moving window: with **Data saver**
  (8 pictures a second) PhoneDesk's screen capture costs 4 % of one core instead of 9 %; at the default 20 pictures
  a second nothing changes, as GNOME already sent about 20.
- **GNOME Shell itself** needs no measurable extra CPU for the screen sharing (±1 %). What it uses goes to drawing
  whatever moves on the screen, which it does with or without PhoneDesk. Turning off animations
  (`gsettings set org.gnome.desktop.interface enable-animations false`) lowers that.
- **Cheaper still:** pick **Data saver** or a lower FPS in Settings, or turn off smooth video.
- Data from the phone to the PC (touches, keys, acknowledgements) stays below 1 KB/s, apart from files, microphone
  (4 KB/s) and camera (up to 190 KB/s).

## Mobile data per hour

| Use | Data per hour, about |
|---|---|
| Office work: reading, typing, clicking | 20–70 MB |
| Terminal only | under 20 MB |
| With the PC's sound on | + up to 45 MB |
| Watching a video on the PC through the phone | 0.5–3.5 GB, depending on the connection |

## System requirements

| | Minimum | Recommended |
|---|---|---|
| Processor | 64-bit dual core | 4 cores, for smooth video |
| Free memory | 300 MB | 500 MB |
| Disk | 60 MB (1 MB PhoneDesk, the rest Python packages) | |
| Python | 3.10 or newer (`./start.sh` installs it if needed) | |
| Upload speed of the PC's internet | 1 Mbit/s for office work | 5 Mbit/s or more for smooth video |
| Phone | A current Chrome, Firefox, Samsung Internet or Safari | Chrome or Edge for the microphone, camera and Share |

- Over the same Wi-Fi the internet speed does not matter.
- Larger screens cost more while they move: 1920 × 1080 has twice the pixels of 1366 × 768. A still screen stays almost
  free.

## Measuring it yourself

```
pidstat -p $(systemctl --user show phonedesk -p MainPID --value) 5     # CPU (needs the sysstat package)
systemctl --user status phonedesk                                     # memory
ss -tin '( sport = :8765 )'                                           # bytes sent per connection
```

# Resource use and system requirements

**English** | Short summary in Hinglish: [README.hi.md](README.hi.md#system-requirements)

How much CPU, memory and network PhoneDesk uses on the PC while **one phone** is connected.

## Test setup

- PC: HP ProBook 430 G6, Intel Core i5-8265U (4 cores, 8 threads, 2018), 7 GB RAM, Ubuntu 26.04, GNOME on Wayland
- Screen: 1366 × 768, picture setting **Balanced** (default: full resolution, up to 20 pictures per second)
- Phone: Chrome on Android (emulated Pixel 7), with smooth video (VP8) turned on
- Network: unlimited (same PC), 10 Mbit/s with 40 ms ping, and 2 Mbit/s with 80 ms ping, simulated
- Every value is the average over 30 seconds. **CPU is given in % of one core**: 50 % means half of one of the
  eight threads, about 6 % of the whole processor.

To get repeatable numbers, the workloads (typing, a video in a window, a fully moving screen) ran on a test copy of
PhoneDesk with a made-up screen. Its own cost is left out. The real screen capture of Wayland was measured separately on
the running service and is listed on its own.

## Results

### PhoneDesk itself

| What happens on the PC | CPU, unlimited | CPU, 10 Mbit/s | CPU, 2 Mbit/s | Data to the phone (unlimited / 10 / 2 Mbit/s) | Pictures per second (unlimited / 10 / 2) |
|---|---|---|---|---|---|
| Running, no phone connected | 0 % | | | 0 | |
| Phone connected, screen still | 1–2 % | 1–2 % | 1–2 % | 0 | 0 |
| Typing, small changes | 7 % | 6 % | 6 % | 20 KB/s | 17 |
| Video playing in a 640 × 360 window | 44 % | 36 % | 26 % | 735 / 635 / 140 KB/s | 16 / 14 / 10 |
| Whole screen moving (scrolling, full-screen video) | 63 % | 51 % | 12 % | 965 / 760 / 185 KB/s | 18 / 13 / 5 |
| Terminal with `top` refreshing twice a second | under 2 % | | | 5 KB/s | |
| PC sound on the phone | 4 % | | | up to 12 KB/s (96 kbit/s) | |

- **The picture adapts to the connection.** PhoneDesk measures how much the connection carries and never sends more. On
  a slow connection it sends fewer pictures, so it also needs less CPU. The data rates above are what the connection
  allowed; on a slower one they go down.
- A still screen costs almost nothing: only areas that change are sent, and each area once more in full sharpness when it
  stops changing.
- Data from the phone to the PC (touches, keys, acknowledgements) stays below 1 KB/s, apart from files you send.

### Always running in the background

Measured on the real service with `PHONEDESK_REMOTE=true`:

| Part | CPU | Memory |
|---|---|---|
| PhoneDesk (Python, including GStreamer and the Wayland screen capture) | 7–12 % with a phone connected | 140–210 MB |
| Wayland screen capture, while something changes on the screen | 6–8 % of the above, also when no phone is connected | included above |
| `cloudflared` (fast route for any network) | 1.5–2 % | 30–45 MB |
| `tailscale funnel` (permanent link) | about 0 % | 5–20 MB |

The Tailscale service itself (`tailscaled`) runs anyway once Tailscale is installed and is not counted here.

### Mobile data per hour

| Use | Data per hour, about |
|---|---|
| Office work: reading, typing, clicking | 20–70 MB |
| Terminal only | under 20 MB |
| With the PC's sound on | + up to 45 MB |
| Watching a video on the PC through the phone | 0.5–3.5 GB, depending on the connection |

**More ➜ Data saver** lowers this further.

## System requirements

| | Minimum | Recommended |
|---|---|---|
| Processor | 64-bit dual core | 4 cores, for smooth video |
| Free memory | 300 MB | 500 MB |
| Disk | 60 MB (1 MB PhoneDesk, the rest Python packages) | |
| Python | 3.10 or newer (tested: 3.10, 3.13, 3.14) | |
| Upload speed of the PC's internet | 1 Mbit/s for office work | 5 Mbit/s or more for smooth video |
| Phone | A current Chrome, Firefox, Samsung Internet or Safari | |

- On Wayland, smooth video and sound need GStreamer (`gstreamer1.0-plugins-good`), which Ubuntu installs by default.
- Over the same Wi-Fi the internet speed does not matter.
- Larger screens cost more: a 1920 × 1080 screen has twice the pixels of 1366 × 768, so expect about twice the CPU and data
  while it moves. A still screen stays almost free.

## Measuring it yourself

While a phone is connected:

```
pidstat -p $(systemctl --user show phonedesk -p MainPID --value) 5     # CPU (needs the sysstat package)
systemctl --user status phonedesk                                     # memory
ss -tin '( sport = :8765 )'                                           # bytes sent per connection
```

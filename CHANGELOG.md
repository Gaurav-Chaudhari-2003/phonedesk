# Changelog

All notable changes. Dates are the release dates on `main`.

## Unreleased

### Added
- **Power saving:** the screen is only captured while a phone watches, and the capture stops 15 seconds after the last
  phone leaves. PhoneDesk uses 0 % CPU when no phone is connected.
- A still screen is checked only 10 times a second, which lowers the cost from about 4 % to 1 % of one core.
- Phones that are not used are disconnected after a set time (default 30 minutes).
- PhoneDesk runs at a lower priority, so other programs on the PC come first.
- **Settings** panel on the phone with every option, including the PC's own settings (saved in `.env`).
- **Phone as microphone** and **phone as webcam** for apps on the PC (Linux, PipeWire).
- **Share ➜ PhoneDesk** from other phone apps, after installing the page as an app.
- Send whole folders from the phone, into any folder on the PC.
- Download a whole folder from the PC as a zip file.
- **Unlock from the phone** (Linux, Wayland): a locked PC shows an Unlock button that takes the PC's password.
- A laptop stays reachable with the lid closed, also when the power fails (Linux, Wayland).
- Media controls: play, pause, next, previous, volume, and what is playing.
- `./start.sh` sets up everything on the first run: missing system parts, Python packages, the link for any network
  (downloads `cloudflared`) and the start after login. macOS starts after login too, and `start-windows.bat` does the same
  on Windows.

### Changed
- The **Sleep** button is gone: a sleeping PC cannot be woken up from the phone.
- The **More** panel is split into **Tools** and **Settings**.
- `./start.sh` shows the links of the running service instead of starting a second copy.

### Fixed
- After a long sleep of the PC the fast route was dead, and phones lost the connection every minute.

## 2026-12-15

- First public version: screen and control from the phone's browser, Wayland support, access from any network, phone
  approval, sharp picture with video for moving areas, sound, terminal, PC panel, start after login.

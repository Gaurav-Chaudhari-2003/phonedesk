# PhoneDesk 📱➜🖥️

Apne PC ki screen mobile pe live dekho aur mobile se hi PC chalao: mouse, keyboard, shortcuts, files, sab kuch.
Phone pe koi app install nahi karni: bas browser mein ek link kholo.

## Setup (sirf ek baar)

1. PC pe **Python 3.9+** install karo (python.org, aur install karte waqt *"Add Python to PATH"* tick karna).
2. Ye `phonedesk` folder PC pe kahin bhi rakh do.
3. Start karo:
   - **Windows:** `start-windows.bat` pe double-click
   - **Mac / Linux:** terminal mein `./start.sh`

   Pehli baar ye apne-aap zaroori cheezein install karega.
4. Terminal mein ek **link aur QR code** dikhega. Phone (usi Wi-Fi pe) se QR scan karo, ho gaya ✅
   (Windows Firewall puchhe to **Private networks** pe *Allow* karo.)

> Link mein ek secret key hai. Ise kisi ko mat dena: jiske paas link hai wo PC chala sakta hai.
> Nayi key banani ho to: `python server.py --new-key`

## Phone se kaise chalayein

**🖱️ Trackpad mode** (default: laptop ke touchpad jaisa)
| Gesture | Kaam |
|---|---|
| 1 ungli sarkao | Pointer move |
| Tap | Left click (2 baar tap = double click) |
| 2 ungli tap | Right click |
| 2 ungli upar/neeche | Scroll |
| Daba ke rakho, phir sarkao | Drag (file/window kheenchna, text select) |
| Pinch | Zoom in/out |

**👆 Direct touch mode** (jahan touch karo wahin click)
| Gesture | Kaam |
|---|---|
| Tap | Wahin click |
| Swipe | Scroll |
| Daba ke rakho | Right click |
| Daba ke rakho, phir sarkao | Drag |
| 2 ungli | Zoom & move |

**Neeche wali bar:**
- **⌨️ Keyboard:** phone ka keyboard khulta hai; jo type karoge wo PC pe type hoga (Hindi bhi).
- **⌘ Keys:** Ctrl/Alt/Shift/Win (ek baar tap = agli key ke liye, do baar = lock), Esc, Tab, arrows,
  F1-F12, Copy/Paste/Undo, Alt+Tab, Task Manager, Volume/Play-Pause...
- **🔍 Zoom:** pointer ke paas zoom / wapas full screen.
- **⚙️ More:** picture quality/FPS, screen select (2 monitor ho to), phone ➜ PC file bhejna,
  clipboard sync, PC lock, full screen.

📌 Tip: phone ko **tirchha (landscape)** karo, screen badi dikhegi. Browser menu ➜ *"Add to Home screen"*
karoge to app jaisa full-screen khulega.

## Ghar ke bahar se (mobile data pe) chalana hai?

Sabse safe aur aasan tarika: **[Tailscale](https://tailscale.com)** (free).
PC aur phone dono pe install karo, same account se login karo, phir phone pe link mein IP ki jagah
PC ka Tailscale IP (`100.x.x.x`) daal do. Port-forwarding (router mein port kholna) **mat karna**: ye unsafe hai.

## Options

```
python server.py --port 8765        # alag port
python server.py --view-only        # phone sirf dekh sakta hai, chala nahi sakta
python server.py --new-key          # nayi secret key (purane link band)
python server.py --upload-dir D:\Phone   # phone se aayi files yahan save hongi
```

## Dhyan rakhne wali baatein
- **Mac:** System Settings ➜ Privacy & Security mein Terminal/Python ko **Screen Recording** aur
  **Accessibility** permission deni hogi.
- **Linux:** X11 session chahiye (Wayland pe screen capture/control nahi chalega). Clipboard ke liye `xclip` install karo.
- **Windows:** "Run as administrator" waali windows (UAC popup, Task Manager) control karni hon to server
  bhi administrator se chalao. Lock screen / Ctrl+Alt+Del pe control nahi hota (Windows ki security).
- Phone se audio (PC ki awaaz) abhi nahi aati.

## Ye kaise kaam karta hai
`server.py` (aiohttp) screen ko `mss` se capture karta hai, JPEG banake WebSocket pe bhejta hai (sirf tab
jab screen badle, aur phone agla frame tabhi maangta hai jab pichhla dikha de, isliye slow Wi-Fi pe lag
jama nahi hota). Phone se aaye touch/keys ko `pynput` (Windows/Mac) ya XTEST (Linux) se PC ke asli
mouse-keyboard events bana deta hai. Phone wala hissa `static/` mein simple HTML/JS hai.

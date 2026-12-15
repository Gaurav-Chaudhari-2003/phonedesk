# PhoneDesk 📱➜🖥️

[English](README.md) | **Hinglish**

Apne PC ki screen mobile pe live dekho aur mobile se hi PC chalao: mouse, keyboard, shortcuts, files, sab kuch.
Phone pe koi app install nahi karni: bas browser mein ek link kholo.

## System requirements

Koi bhi 64-bit dual-core PC aur 300 MB khaali RAM kaafi hai. Ek phone connected ho aur screen ruki ho to PhoneDesk ek CPU
core ka sirf 1–2 % leta hai aur kuch nahi bhejta. Type karte waqt lagbhag 7 % aur 20 KB/s, poori screen hil rahi ho to
ek core ka 63 % tak aur 1 MB/s (slow network pe kam). Mobile data pe normal kaam mein lagbhag 20–70 MB har ghante.
Poore test aur numbers: [RESOURCES.md](RESOURCES.md).

## Setup (sirf ek baar)

1. PC pe **Python 3.10+** install karo (python.org, aur install karte waqt *"Add Python to PATH"* tick karna).
2. Project PC pe lao:
   ```
   git clone https://github.com/Gaurav-Chaudhari-2003/phonedesk.git
   cd phonedesk
   ```
3. Start karo:
   - **Windows:** `start-windows.bat` pe double-click
   - **Mac / Linux:** terminal mein `./start.sh`

   Pehli baar ye apne-aap zaroori cheezein install karega.
4. Terminal mein ek **link aur QR code** dikhega. Phone (usi Wi-Fi pe) se QR scan karo, ho gaya ✅
   (Windows Firewall puchhe to **Private networks** pe *Allow* karo.)

> Link mein ek secret key hai. Ise kisi ko mat dena.
> Nayi key banani ho to: `python server.py --new-key`
>
> Same Wi-Fi wala link encrypted nahi hota (HTTP), isliye use sirf bharose wale Wi-Fi pe chalao.

## Kaunse phone connect ho sakte hain

**Sabse pehla phone** jo link kholta hai, use apne-aap ijazat mil jaati hai, isliye setup ke turant baad apna phone khol
lo. Uske baad har naye phone ko rukna padta hai: PC pe **Allow / Deny** wala notification aata hai (aur jo phone pehle se
connected hai us pe bhi). Allow tabhi karna jab naye phone pe wahi 4 number ka code dikhe.

List dekhna ya phone hatana: **More ➜ Phones that may connect**, ya PC pe:
```
.venv/bin/python server.py --devices       # list
.venv/bin/python server.py --allow 1234    # is code wale phone ko ijazat do
.venv/bin/python server.py --remove ID     # ek phone hatao, ya "all"
```
Doosra browser, private tab, ya internet link ki jagah Wi-Fi wala link naya phone maana jaata hai.

## Phone se kaise chalayein

Page hamesha **tirchha (landscape)** khulta hai, phone seedha pakdo tab bhi. Pehle tap pe full screen ho jaata hai. Seedhe
phone pe type karte waqt page thodi der ke liye seedha ho jaata hai, taaki keyboard ke saath zyada jagah mile.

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

**Right side wali patti:** **›** se chhupao, chhote **‹** handle se wapas lao. **📌** on ho to patti picture ke bagal mein
rehti hai; off ho to picture ke upar dikhti hai aur screen chhoote hi khud chhup jaati hai.
- **⌨️ Keyboard:** phone ka keyboard khulta hai; jo type karoge wo PC pe type hoga (Hindi bhi).
- **⌘ Keys:** Ctrl/Alt/Shift/Win (ek baar tap = agli key ke liye, do baar = lock), Esc, Tab, arrows,
  F1-F12, Copy/Paste/Undo, Alt+Tab, Task Manager, Volume/Play-Pause...
- **🔍 Zoom:** pointer ke paas zoom / wapas full screen.
- **💻 Terminal:** PC ka terminal phone pe khulta hai (neeche dekho).
- **⚡ PC:** CPU, memory, temperature, battery; PC ki awaaz phone pe; apne khud ke button; lock, sleep, restart, shut down;
  koi bhi app kholna.
- **⚙️ More:** picture quality/FPS, screen select (2 monitor ho to), file bhejna aur PC se file lena,
  clipboard sync, phones ki list, full screen, "always sideways" on/off.

**Apne button:** **PC ➜ ＋ Add** mein koi bhi command daalo, phir ek tap se chalegi. Hatane ke liye button daba ke rakho.

📌 Tip: Browser menu ➜ *"Add to Home screen"*
karoge to app jaisa full-screen khulega.

## Terminal

Patti mein **💻 Terminal** dabao aur command chalao. Ctrl, Esc, Tab aur arrows ke button saath mein hain, swipe se scroll
hota hai. **+** se aur terminal khulte hain (6 tak). Panel band karne ya network katne se chalti command band nahi hoti: dobara kholo, wahin milega. `exit` likhne
se ya PhoneDesk band hone se session khatam hota hai.

Terminal PC ki screen lock hone pe bhi chalta hai. Band karna ho to `.env` mein `PHONEDESK_TERMINAL=false`.
(Sirf Linux aur Mac pe.)

## Apne-aap start hona (Linux)

```
./autostart.sh install
```

Iske baad PhoneDesk har login pe khud start hoga, aur crash hua to dobara chalega. Kisi bhi network wala link bhi chahiye
to `.env` mein `PHONEDESK_REMOTE=true` karo. Baaki commands: `status`, `restart`, `logs`, `remove`. Link dekhna ho to
`./start.sh` chalao.

PC restart hone ke baad **PC pe ek baar login karna padta hai**, tabhi screen milti hai. Automatic login (GNOME Settings
➜ System ➜ Users) on karoge to iski zaroorat nahi, par phir PC on karne wala koi bhi bina password andar aa jayega.

## Kisi bhi network se chalana (mobile data, doosra Wi-Fi)

```
./start.sh --remote
```

**"From ANY network, no app needed"** wala link/QR phone ke browser mein kholo. **Phone pe koi app nahi chahiye**, aur ye
link hamesha same rehta hai, isliye Home screen pe add kar lo.

PC pe ek baar ka setup: [Tailscale](https://tailscale.com) (login karke *Funnel* enable karo) aur `cloudflared`.
Tailscale Funnel permanent link deta hai, par uske server door hain. Isliye page khulne ke baad screen aur mouse ka data
paas wale Cloudflare raaste se chalta hai (ping kam). Wo raasta toot jaye to phone khud Funnel pe aa jaata hai aur baad
mein wapas tez raaste pe. Sirf `cloudflared` ho to bhi chalega, bas link har baar badlega.

- Jab tak PhoneDesk `--remote` ke saath chal raha hai, **link internet pe khula hai**. Suraksha secret key
  (`#k=...`) aur allowed phones ki list se hai, isliye link kisi ko mat dena. Kaam khatam to `Ctrl+C`.
- Link leak ho jaye to `./start.sh --remote --new-key` (phir naya QR scan karna padega).
- Router mein port-forwarding mat karna: unsafe hai.

### Slow network
Sirf screen ka badla hua hissa jaata hai, aur quality network ki speed ke hisaab se khud kam-zyada hoti hai: scroll ya
video mein picture dhundhli lage to theek hai, rukte hi sharp ho jaati hai. Phir bhi slow ho to
**More ➜ Data saver** dabao.

## Settings (`.env`)

Pehli baar start karne pe `.env.example` se apne-aap `.env` ban jaati hai, aur usme ek random secret key daal di jaati
hai. Settings `.env` mein badlo, phir PhoneDesk dobara start karo.

| Setting | Kaam | Default |
|---|---|---|
| `PHONEDESK_KEY` | Link ki secret key (khaali = apne-aap banegi) | random |
| `PHONEDESK_NAME` | Phone pe dikhne wala naam | PC ka hostname |
| `PHONEDESK_REMOTE` | `true` = hamesha kisi bhi network wala link | `false` |
| `PHONEDESK_HOST` / `PHONEDESK_PORT` | Server ka address aur port | `0.0.0.0` / `8765` |
| `PHONEDESK_VIEW_ONLY` | `true` = phone sirf dekh sakta hai | `false` |
| `PHONEDESK_TERMINAL` | `false` = phone se terminal nahi khulega | `true` |
| `PHONEDESK_NOTIFY` | Phone connect hone pe PC pe notification | `true` |
| `PHONEDESK_ALLOW_SLEEP` | `true` = PC apne-aap lock/sleep ho sakta hai (Wayland) | `false` |
| `PHONEDESK_UPLOAD_DIR` | Phone se aayi files ka folder | `~/Downloads/PhoneDesk` |
| `PHONEDESK_FILES_DIR` | Phone is folder se files le sakta hai (chhupi files nahi) | home folder |

> `.env` mein tumhari secret key hoti hai: ise kabhi commit ya share mat karna. (`.gitignore` mein pehle se hai.)

## Options

Ye options `.env` ki setting se upar chalte hain. `.env` mein `true` ki hui cheez ek baar ke liye band karni ho to
`--no-` lagao, jaise `--no-remote`.

```
python server.py --remote           # kisi bhi network se chalne wala link
python server.py --port 8765        # alag port
python server.py --allow-sleep      # PC ko apne-aap lock/sleep hone do (Linux Wayland)
python server.py --view-only        # phone sirf dekh sakta hai, chala nahi sakta
python server.py --new-key          # nayi secret key (purane link band)
python server.py --upload-dir D:\Phone   # phone se aayi files yahan save hongi
```

## Dhyan rakhne wali baatein
- **Mac:** System Settings ➜ Privacy & Security mein Terminal/Python ko **Screen Recording** aur
  **Accessibility** permission deni hogi.
- **Linux (Wayland, jaise Ubuntu GNOME):** pehli baar PC pe ek permission dialog aayega: screen chuno,
  **Allow Remote Interaction** on karo, **Share** dabao. Uske baad yaad rehta hai. Dialog na aaye aur error ho to:
  `sudo apt install python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-pipewire gstreamer1.0-gl`
  - PhoneDesk chalte waqt PC apne-aap **lock ya sleep nahi hoga**, kyunki lock hote hi GNOME remote control band
    kar deta hai. Yaani PC khula rahega: aas-paas koi aur ho to dhyan rakhna.
  - PC lock ho jaye to unlock PC pe hi karna padega.
  - Hindi/emoji clipboard se paste hote hain (Ctrl+V), isliye terminal mein type nahi honge.
  - PC ke asli mouse ka pointer phone pe nahi dikhta, sirf phone wala pointer dikhta hai.
- **Linux (X11):** clipboard ke liye `xclip` install karo.
- **Windows:** "Run as administrator" waali windows (UAC popup, Task Manager) control karni hon to server
  bhi administrator se chalao. Lock screen / Ctrl+Alt+Del pe control nahi hota (Windows ki security).
- PC ki awaaz aur smooth video sirf tab chalte hain jab PC pe Linux ho.
- Band ya sleep mein pade PC ko phone se on nahi kar sakte.

## Ye kaise kaam karta hai
`server.py` (aiohttp) screen ko `mss` se (Wayland pe `wayland.py`: portal + PipeWire se) capture karta hai, badle hue hisse WebSocket pe bhejta hai: turant JPEG,
aur rukte hi bilkul saaf WebP. Bada hissa hil raha ho to VP8 video (`media.py`).
Phone har update ka jawab deta hai; usse speed naap ke utna hi bheja jaata hai jitna network sambhal sake, isliye
lag jama nahi hota. Phone se aaye touch/keys ko `pynput` (Windows/Mac), portal (Wayland) ya XTEST (X11) se PC ke asli
mouse-keyboard events bana deta hai. Phone wala hissa `static/` mein simple HTML/JS hai.

## License
[MIT](LICENSE)

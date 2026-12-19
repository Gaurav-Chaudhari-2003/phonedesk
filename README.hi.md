<div align="center">

# PhoneDesk 📱➜🖥️

**Apna PC phone ke browser se chalao. Kahin se bhi, phone pe koi app nahi.**

[![Tests](https://github.com/Gaurav-Chaudhari-2003/phonedesk/actions/workflows/test.yml/badge.svg)](https://github.com/Gaurav-Chaudhari-2003/phonedesk/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)
[![Sponsor](https://img.shields.io/badge/sponsor-%E2%9D%A4-ea4aaa)](https://github.com/sponsors/Gaurav-Chaudhari-2003)

[English](README.md) | **Hinglish** | [Website](https://gaurav-chaudhari-2003.github.io/phonedesk/)

<img src="docs/screenshot-main.jpg" alt="Phone pe PC ka desktop, right side mein PhoneDesk ke button" width="760">

</div>

Train mein bug fix karo, sofa se build chalao, bhooli hui file utha lo, ya phone ko PC ka webcam bana do. PhoneDesk PC ki
screen phone pe live dikhata hai aur phone se hi PC chalata hai: mouse, keyboard, terminal, files, awaaz, mic aur camera.
Ek script sab setup kar deti hai, uske baad PC ke saath apne-aap chalu hota hai.

## Kyun PhoneDesk

- **Phone pe kuch install nahi.** Browser mein link kholo. Chaaho to Home screen pe add kar lo.
- **PC pe halka.** Koi phone connected nahi to **0 % CPU**. Screen ruki ho to ek core ka lagbhag 1 %. Aur tumhare baaki
  programs ko pehle CPU milta hai. [Numbers](#performance).
- **Kisi bhi network se.** Same Wi-Fi, mobile data, ya doosra Wi-Fi. Router mein port kholne ki zaroorat nahi.
- **Safe.** Link mein secret key, aur har naye phone ko PC pe ek baar Allow karna padta hai.
- **Saaf aur tez.** Sirf badla hua hissa jaata hai, text PC jaisa sharp, hilti cheezein video jaisi, slow network pe bhi
  chalta hai.
- **Open source**, simple Python aur JavaScript, koi account nahi.

## Features

<img src="docs/screenshot-panels.jpg" alt="PC panel, Tools panel aur Settings panel" width="100%">

| | |
|---|---|
| 🖱️ **Control** | Trackpad ya direct touch, right click, drag, scroll, pinch zoom, saari keys aur shortcuts |
| 💻 **Terminal** | Asli shell, tabs ke saath; phone disconnect ho to bhi command chalti rehti hai (Linux, macOS) |
| 📁 **Files** | Phone se files ya poora folder PC ke kisi bhi folder mein bhejo; PC se file ya **poora folder zip** mein lo |
| 📤 **Share ➜ PhoneDesk** | Kisi bhi app se photo, file ya text seedha PC pe bhejo |
| 📋 **Clipboard** | Phone aur PC ke beech copy-paste |
| 🔊 **Awaaz** | PC ki awaaz phone pe |
| 🎤 **Phone ka mic** | Phone ka mic PC pe mic ban jaata hai: call, recording (Linux) |
| 📷 **Phone ka camera** | Phone ka camera PC pe webcam ban jaata hai, aage ya peeche wala (Linux) |
| ⏯️ **Media controls** | Play, pause, next, volume, aur kya chal raha hai |
| ⚡ **PC panel** | CPU, memory, temperature, battery, network aur disk ki speed, PhoneDesk khud kitna le raha hai, apps kholna, lock, restart, shut down, apne button |
| 🔋 **Power bachao** | Koi nahi dekh raha to screen capture band, idle phone disconnect, low priority |
| ⚙️ **Settings** | Saari settings phone pe ek hi jagah, PC wali bhi |

## Setup (sirf ek baar)

**1. Download karo**

```
git clone https://github.com/Gaurav-Chaudhari-2003/phonedesk.git
cd phonedesk
```

**2. Ek baar chalao**

- **Linux / macOS:** `./start.sh`
- **Windows:** `start-windows.bat` pe double-click

Pehli baar ye sab khud set karta hai, sirf haan/na puchhta hai:

1. Jo missing hai wo install: Python, aur Linux pe GStreamer aur Wayland wale parts (ek baar password maangega).
2. PhoneDesk ke Python packages ek alag `.venv` folder mein.
3. **Kisi bhi network** wala link chahiye? Uske liye `cloudflared` download karta hai.
4. Har login pe **apne-aap start** ho?

**3. Phone pe link kholo**

Terminal mein link aur QR code dikhega. Phone se scan karo. Pehle phone ko apne-aap ijazat mil jaati hai.

Linux Wayland pe PC ek baar permission maangega: screen chuno, **Allow Remote Interaction** on karo, **Share** dabao. Bas.
Ab PhoneDesk PC ke saath khud chalu hoga, aur link dobara dekhna ho to `./start.sh` chalao.

> [!WARNING]
> Link mein secret key hai. Kisi ko mat dena, screenshot mein mat dikhana. Nayi key: `./start.sh --new-key`, phir
> `./autostart.sh restart`. Purane link band ho jaate hain.

## Performance

2018 wala laptop (Intel Core i5-8265U, 4 core / 8 thread, 1366 × 768 screen), ek phone. CPU **ek core** ke % mein; poore
processor mein 8 hain.

| Kya ho raha hai | CPU | Phone ko data |
|---|---|---|
| **Koi phone connected nahi** | **0 %**, screen capture band | 0 |
| Phone connected, screen ruki hui | 1 % | 0 |
| Typing | 16–19 % | 20 KB/s |
| Window mein video | 70–87 % | 750 KB/s |
| Poori screen hil rahi | lagbhag 90 % | 930 KB/s |
| Terminal | 5 % se kam | 5 KB/s |
| Awaaz / mic / camera | 7 % / 6 % / 15 % | |

Memory: lagbhag 135 MB. Mobile data: normal kaam mein 20–70 MB har ghante. Poori jaankari: [RESOURCES.md](RESOURCES.md).

## Phone se kaise chalayein

| | 🖱️ Trackpad mode (default) | 👆 Direct touch mode |
|---|---|---|
| Tap | Pointer pe left click | Jahan tap, wahin click |
| 1 ungli sarkao | Pointer move | Scroll |
| Daba ke rakho, phir sarkao | Drag | Drag |
| 2 ungli tap | Right click | Right click |
| 2 ungli sarkao | Scroll | Pan |
| Pinch | Zoom | Zoom |

Page tirchha (landscape) dikhta hai, right side ki patti mein paanch button: **Keyboard**, **Keys** (Ctrl, Alt, F-keys,
shortcuts), **Zoom**, **Terminal** aur **Menu**. Menu mein teen tab: **PC** (status, network speed, media, power, apps),
**Tools** (files, clipboard, awaaz, mic, camera) aur **Settings**. Patti ke upar **›** se use chhupao, aur chhote 🖱️ / 👆
icon se trackpad aur direct touch badlo.

**Doosre apps se Share:** *kisi bhi network* wala link Chrome mein kholo, **Install app** ya **Add to Home screen**
dabao. Ab phone ke Share menu mein PhoneDesk dikhega. Files PC pe save hongi, text clipboard box mein aayega.

**Mic aur camera** ke liye *kisi bhi network* wala (https) link chahiye, kyunki browser inhe sirf secure page pe chalne
dete hain. Phir PC ke app mein "Phone microphone (PhoneDesk)" ya "Phone camera (PhoneDesk)" chuno.

**Apne button:** **PC ➜ ＋ Add** se koi bhi command ek tap pe.

### Kaunse phone connect ho sakte hain

Pehla phone apne-aap allowed. Baaki har phone tab tak rukta hai jab tak PC ke notification mein (ya pehle se connected phone
pe) **Allow** na dabao. Allow tabhi karo jab wahi 4 number ka code dikhe. List: **Menu ➜ Settings ➜ Phones that may connect**.
PC pe:

```
.venv/bin/python server.py --devices        # list
.venv/bin/python server.py --allow 1234     # is code wale phone ko ijazat
.venv/bin/python server.py --remove ID      # ek phone hatao, ya "all"
```

## Kisi bhi network se

Pehli baar `./start.sh` khud puchhta hai. Baad mein: `./start.sh --setup`.

| PC pe kya hai | Nateeja |
|---|---|
| `cloudflared` (`./start.sh` download karta hai) | Har jagah chalta hai, PhoneDesk restart pe link badalta hai |
| saath mein [Tailscale](https://tailscale.com) Funnel ke saath | **Link kabhi nahi badalta**, phir bhi tez Cloudflare raasta |

Dono mein phone pe koi app nahi. Data HTTPS se encrypted hai. Jab tak ye link on hai, PhoneDesk internet se reachable hai
aur secret key aur allowed phones ki list se protected hai.

## Settings

Zyadatar settings phone pe **Settings** mein badal sakte ho, PC wali bhi. Ye `.env` mein save hoti hain (pehli baar
[`.env.example`](.env.example) se banti hai). Haath se badlo to PhoneDesk restart karo.

| Setting | Kaam | Default | Phone pe |
|---|---|---|---|
| `PHONEDESK_IDLE_MINUTES` | Itni der use na ho to phone disconnect: 0 (kabhi nahi), 5, 15, 30, 60, 120 | `30` | ✅ |
| `PHONEDESK_LOW_PRIORITY` | PC ke baaki programs ko pehle CPU | `true` | ✅ |
| `PHONEDESK_TERMINAL` | Phone se terminal khul sakta hai | `true` | ✅ |
| `PHONEDESK_NOTIFY` | Phone connect hone pe PC pe notification | `true` | ✅ |
| `PHONEDESK_ALLOW_SLEEP` | PC khud lock/sleep ho sake (Wayland pe lock hote hi control band) | `false` | ✅ |
| `PHONEDESK_REMOTE` | Kisi bhi network wala link (`--remote`) | `false` | |
| `PHONEDESK_VIEW_ONLY` | Phone sirf dekh sake, chala na sake (`--view-only`) | `false` | |
| `PHONEDESK_UPLOAD_DIR` | Phone se aayi files kahan jaayein | `~/Downloads/PhoneDesk` | |
| `PHONEDESK_FILES_DIR` | Phone is folder ki files dekh sake (chhupi files kabhi nahi) | home folder | |
| `PHONEDESK_NAME`, `_HOST`, `_PORT`, `_KEY` | Naam, address, port (`8765`), secret key | | |

**Apne-aap start:** `./autostart.sh install | status | restart | logs | remove`. PC restart ke baad PC pe ek baar login
karna padta hai, tabhi screen milti hai.

## Zaroorat aur status

- **PC:** Linux (Wayland ya X11), Windows 10/11 ya macOS; 64-bit dual core, 300 MB khaali RAM, Python 3.10+ (na ho to setup
  install kar deta hai).
- **Phone:** naya Chrome, Edge, Firefox, Samsung Internet ya Safari. Mic, camera aur Share Chrome mein sabse achha.

> **Status:** Ubuntu 26.04 GNOME Wayland pe roz use hota hai. Windows aur macOS automatic tests pass karte hain, par asli
> machine pe abhi try nahi hua. Report aur fix bhejo, swagat hai.

**Dhyan rakhne wali baatein:**
- Awaaz, smooth video, phone ka mic aur camera sirf Linux PC pe.
- Band ya sleep wala PC phone se on nahi hota. Wayland pe PhoneDesk chalte waqt PC khud lock/sleep nahi hota, jab tak
  Settings mein allow na karo.
- Wayland: GNOME apni lock screen kisi ko nahi dikhata. PC lock ho to phone pe **Unlock** button aata hai, wahan PC ka
  password daalo. Iske liye *any network* (https) wala link chahiye. 5 galat password ke baad 5 minute rukna padta hai.
- Linux laptop dhakkan band karne pe so jata hai. Charger laga ho tab jaga rakhna ho to
  `/etc/systemd/logind.conf.d/50-phonedesk-lid.conf` mein `[Login]` aur agli line pe `HandleLidSwitchExternalPower=ignore`
  likho, phir `sudo systemctl reload systemd-logind` chalao.
- Wayland: Hindi/emoji Ctrl+V se paste hote hain, zyadatar terminal mein nahi chalte.
- Windows: lock screen aur Ctrl+Alt+Del control nahi hote.
- macOS: System Settings ➜ Privacy & Security mein terminal ko **Screen Recording** aur **Accessibility** do.

**Problem ho to:** link bhool gaye to `./start.sh`; kaali screen to `./autostart.sh restart` aur PC pe dialog accept
karo; baaki ke liye `./autostart.sh logs` dekho aur
[issue kholo](https://github.com/Gaurav-Chaudhari-2003/phonedesk/issues).

## PhoneDesk Pro (waitlist)

PhoneDesk muft hai aur rahega. Ek chhota paid add-on soch rahe hain: aisa link jo kabhi na badle, bina Tailscale ya
Cloudflare setup ke. Chahiye? [Waitlist](https://github.com/Gaurav-Chaudhari-2003/phonedesk/discussions/1) pe 👍 karo.

## Sponsors

PhoneDesk muft hai aur khaali samay mein banta hai. [Sponsors](https://github.com/sponsors/Gaurav-Chaudhari-2003) ki madad
se yeh sabke liye muft rehta hai aur aur systems pe test ho pata hai.

**Pehle sponsor bano!** $5 mahina se tumhara naam yahan dikhega, $50 mahina se tumhari company ka logo.

<a href="https://github.com/sponsors/Gaurav-Chaudhari-2003"><img src="https://img.shields.io/badge/Sponsor%20PhoneDesk-%E2%9D%A4-ea4aaa?style=for-the-badge" alt="Sponsor PhoneDesk"></a>

## License

[MIT](LICENSE)

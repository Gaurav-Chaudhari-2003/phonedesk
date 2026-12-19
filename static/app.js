'use strict';
/* PhoneDesk client: shows the PC screen and turns touches/keys into PC input. */

const $ = (s) => document.querySelector(s);
const stage = $('#stage'), screenEl = $('#screen'), cv = $('#cv'), ctx = cv.getContext('2d');
const cursorEl = $('#cursor'), kbd = $('#kbd');

// ------------------------------------------------------------------ access key
const keyIn = (s) => (s.match(/[?&#]k=([\w-]+)/) || [])[1]; // newer links use #k=, older ones ?k=
const linkKey = keyIn(location.hash) || keyIn(location.search);
let token = linkKey || localStorage.getItem('pd_key') || '';
if (linkKey) {
  localStorage.setItem('pd_key', token);
  history.replaceState(null, '', location.pathname); // keep the key out of the address bar
}
async function askKey() {
  const k = await ask({ title: 'Access key', text: 'Enter the key shown on the PC: the part after k= in the link, or the whole link.',
    ok: 'Save', input: token });
  if (k) { token = keyIn(k) || k.trim(); localStorage.setItem('pd_key', token); }
}

// This browser's own secret. The PC remembers it once somebody allowed this phone there.
let me = localStorage.getItem('pd_device');
if (!me) {
  me = Array.from(crypto.getRandomValues(new Uint8Array(24)), (b) => b.toString(16).padStart(2, '0')).join('');
  localStorage.setItem('pd_device', me);
}
const hello = async () => ({ t: 'auth', k: token, d: me, name: await phoneName });
const phoneName = (async () => { // only so that people recognise it in the list on the PC
  const ua = navigator.userAgent;
  const has = (list) => list.find(([, re]) => re.test(ua)) || ['Phone'];
  const [app] = has([['Firefox', /Firefox|FxiOS/], ['Samsung Internet', /SamsungBrowser/], ['Edge', /Edg/], ['Opera', /OPR/],
    ['Chrome', /Chrome|CriOS/], ['Safari', /Safari/], ['Browser', /./]]);
  const [os] = has([['iPhone', /iPhone/], ['iPad', /iPad/], ['Android', /Android/], ['Windows', /Windows/], ['Mac', /Macintosh/], ['Linux', /Linux/]]);
  let model = '';
  try { model = (await navigator.userAgentData.getHighEntropyValues(['model'])).model; } catch (e) { /* not in this browser */ }
  return `${model || os} · ${app}`;
})();

// ------------------------------------------------------------------ settings
const PRESETS = {
  saver: { quality: 60, scale: 0.6, fps: 8 },
  balanced: { quality: 85, scale: 1, fps: 20 },
  sharp: { quality: 95, scale: 1, fps: 30 },
};
const S = Object.assign({ mode: 'trackpad', speed: 1.6, monitor: 1, land: true, pin: true, video: true, hidePause: true, v: 1 }, PRESETS.balanced,
  JSON.parse(localStorage.getItem('pd_settings') || '{}'));
if (S.v < 2) Object.assign(S, PRESETS.balanced, { v: 2 }); // older versions saved a blurry picture as the default
const saveS = () => localStorage.setItem('pd_settings', JSON.stringify(S));

// ------------------------------------------------------------------ connection
let ws = null, info = { platform: 'win', monitors: [], viewOnly: false };
let allowed = false;        // the PC accepted this phone on the current connection
let frameW = 0, frameH = 0;
let waiting = '';           // why the PC has no picture right now
let drawing = Promise.resolve(); // frames are drawn strictly one after another
const cur = { x: 0.5, y: 0.5, vis: false };
const stats = { bytes: 0, frames: 0, rtt: 0 };

function send(o) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(o)); }
function sendCfg() { send({ t: 'cfg', quality: S.quality, scale: S.scale, fps: S.fps, monitor: S.monitor, video: canVideo && S.video }); }
// No pictures while nobody looks at them: the terminal is open, or the phone is put away / shows another app.
// Without anybody watching, the PC stops sharing its screen altogether and uses next to no power.
function sendPause() { send({ t: 'pause', on: Term.open || (S.hidePause && document.hidden) }); }
document.addEventListener('visibilitychange', () => { if (allowed) sendPause(); });

// The permanent link (*.ts.net) goes through far-away servers. The PC also has a nearby address that
// changes on every start: ask for it and run the live connection over that one.
const viaFunnel = location.hostname.endsWith('.ts.net');
let onFast = false, fastFails = 0, fastRest = 0;
async function fastUrl() {
  if (!viaFunnel || Date.now() < fastRest) return null;
  try {
    const r = await fetch('/api/fast', { headers: { 'X-Token': token }, signal: AbortSignal.timeout(8000) });
    return r.ok ? (await r.json()).url : null;
  } catch (e) { return null; }
}
if (viaFunnel) setInterval(async () => { // on the slow route: switch as soon as the fast one is up
  if (onFast || !ws || ws.readyState !== 1 || g) return;
  const url = await fastUrl();
  if (!url) return;
  try { await fetch(url, { mode: 'no-cors', signal: AbortSignal.timeout(8000) }); } // does this phone reach it?
  catch (e) { fastRest = Date.now() + 120000; return; } // then keep the connection that works
  if (!onFast && ws && ws.readyState === 1 && !g) ws.close();
}, 15000);

async function connect() {
  const fast = await fastUrl();
  onFast = !!fast;
  let opened = false;
  ws = new WebSocket((fast || location.origin).replace(/^http/, 'ws') + '/ws');
  ws.binaryType = 'arraybuffer';
  ws.onopen = async () => { opened = true; if (fast) fastFails = 0; send(await hello()); };
  ws.onmessage = onMessage;
  ws.onclose = (e) => {
    if (fast && !opened && ++fastFails >= 2) { fastFails = 0; fastRest = Date.now() + 45000; } // use the slow route for a while
    allowed = false;
    document.body.classList.remove('online');
    waiting = '';
    $('#stat').textContent = 'Disconnected, retrying…';
    $('#barStat span').textContent = '–';
    if (e.code === 4403) { $('#stat').textContent = 'Wrong access key'; askKey().then(connect); return; }
    if (e.code === 4408) {
      gate('Disconnected to save power', 'Nobody used PhoneDesk on this phone for a while, so the PC stopped sending.\n'
        + 'You can change the time in Settings.', '', 'Connect again');
      return;
    }
    if (e.code === 4404) {
      gate('This phone is not allowed', 'Nobody allowed it on the PC in time, it was denied, or it was removed.\n'
        + 'A denied phone can be allowed again in the list of phones.', '', 'Ask again');
      return;
    }
    setTimeout(connect, 1500);
  };
}

function onAllowed(m) {
  allowed = true;
  gate();
  document.body.classList.add('online');
  info.terminal = m.terminal;
  $('#btnTerm').hidden = !m.terminal;
  $('#soundBtn').hidden = !m.sound;
  Phone.features(m); // phone.js: microphone and camera
  sendCfg();
  sendPause();
  if (Term.open) { Term.reroute(); Term.connect(); }
}

// Full-page message while this phone may not see the PC.
function gate(title, text, code, button) {
  $('#gate').hidden = !title;
  if (!title) return;
  $('#gate h2').textContent = title;
  $('#gate p').textContent = text;
  $('#gateCode').textContent = code || '';
  $('#gateBtn').hidden = !button;
  $('#gateBtn').textContent = button || '';
}
$('#gateBtn').addEventListener('click', () => { gate('Asking the PC…', '', '', ''); connect(); });

// ------------------------------------------------------------------ phones that may connect
let phones = { me: '', items: [] }, askedFor = '';
const ago = (sec) => {
  const s = Math.max(0, Date.now() / 1000 - sec);
  return s < 90 ? 'just now' : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
};
function onDevices(m) {
  phones = m;
  const box = $('#phones');
  box.innerHTML = '';
  for (const d of m.items) {
    const row = document.createElement('div'), txt = document.createElement('div'), sub = document.createElement('small');
    row.className = 'phone';
    txt.textContent = d.name + (d.id === m.me ? ' (this phone)' : '');
    sub.textContent = { pending: `waiting, code ${d.code}`, blocked: 'denied' }[d.status] || (d.online ? '🟢 connected' : ago(d.seen));
    sub.textContent += ` · ${d.ip}`;
    txt.appendChild(sub);
    row.appendChild(txt);
    if (d.status !== 'allowed') row.appendChild(btn('Allow', () => send({ t: 'device', id: d.id, do: 'allow' })));
    row.appendChild(btn('Remove', async () => {
      const text = d.id === m.me ? 'This phone loses its access now and has to be allowed again.' : 'It is disconnected now and has to be allowed again.';
      if (await ask({ title: `Remove ${d.name}?`, text, ok: 'Remove' })) send({ t: 'device', id: d.id, do: 'remove' });
    }));
    box.appendChild(row);
  }
  askAboutNewPhone();
}
async function askAboutNewPhone() {
  const waitingPhone = phones.items.find((d) => d.status === 'pending');
  if (askedFor && !phones.items.some((d) => d.id === askedFor && d.status === 'pending')) closeAsk(); // answered elsewhere
  if (!waitingPhone || askedFor === waitingPhone.id) return;
  const { id, name, ip, code } = waitingPhone;
  askedFor = id;
  buzz(60);
  const yes = await ask({ title: 'Allow a new phone?', ok: 'Allow', cancel: 'Deny',
    text: `${name} (${ip}) wants to see and control the PC.\nAllow it only if that phone shows the code ${code}.` });
  if (yes !== undefined) send({ t: 'device', id, do: yes ? 'allow' : 'block' });
}

// ------------------------------------------------------------------ settings kept on the PC (for all phones)
const PC_SET = ['idle_minutes', 'terminal', 'notify', 'keep_awake', 'low_priority'];
function onPcSettings(m) {
  const sel = $('#idle_minutes');
  if (!sel.options.length) {
    for (const v of m.idle) sel.appendChild(Object.assign(document.createElement('option'), { value: v, textContent: v ? (v < 60 ? `${v} min` : `${v / 60} h`) : 'never' }));
  }
  for (const name of PC_SET) {
    const el = $('#' + name);
    if (el.type === 'checkbox') el.checked = !!m.items[name]; else el.value = m.items[name];
    el.disabled = !m.edit;
  }
  $('#terminalSet').hidden = !m.has.terminal;
  $('#awakeSet').hidden = !m.has.keep_awake;
  info.terminal = m.items.terminal;
  $('#btnTerm').hidden = !m.items.terminal;
  if (!m.items.terminal && Term.open) Term.hide();
}
for (const name of PC_SET) {
  $('#' + name).addEventListener('change', (e) => {
    const el = e.target;
    send({ t: 'pcset', name, value: el.type === 'checkbox' ? el.checked : parseInt(el.value, 10) });
    toast('Saved on the PC');
  });
}

// Own dialogs: the browser's would end full screen, and could not be turned sideways.
// Result: true / false, or the text / null with an input, or undefined when closed by the page.
let closeAsk = () => {};
function ask({ title, text = '', ok = 'OK', cancel = 'Cancel', input, secret = false }) {
  closeAsk();
  const box = $('#dlg'), field = $('#dlg input'), typed = input !== undefined;
  $('#dlg h2').textContent = title;
  $('#dlg p').textContent = text;
  $('#dlgYes').textContent = ok;
  $('#dlgNo').textContent = cancel;
  field.hidden = !typed;
  field.type = secret ? 'password' : 'text';
  field.value = typed ? input : '';
  box.hidden = false;
  if (typed) field.focus();
  return new Promise((done) => {
    const end = (v) => { box.hidden = true; field.value = ''; field.blur(); closeAsk = () => {}; done(v); };
    closeAsk = () => end(undefined);
    $('#dlg form').onsubmit = (e) => { e.preventDefault(); end(typed ? field.value : true); };
    $('#dlgNo').onclick = () => end(typed ? null : false);
  });
}

function onMessage(e) {
  if (typeof e.data === 'string') {
    const m = JSON.parse(e.data);
    if (m.t === 'hello') { setWaiting(''); onHello(m); }
    else if (m.t === 'features') onAllowed(m);
    else if (m.t === 'devices') onDevices(m);
    else if (m.t === 'pcsettings') onPcSettings(m);
    else if (onPc[m.t]) onPc[m.t](m); // pc.js
    else if (m.t === 'pending') {
      gate('Waiting for the PC', 'This phone is new. Press "Allow" in the notification on the PC, or on a phone that is already connected.\nIt shows the same code:', m.code);
    }
    else if (m.t === 'wait') setWaiting(m.text, m.locked);
    else if (m.t === 'pong') stats.rtt = Math.round(performance.now() - m.ts);
    else if (m.t === 'clip') { $('#clipText').value = m.text; toast('Got the PC clipboard'); }
    return;
  }
  const buf = e.data, dv = new DataView(buf);
  const flags = dv.getUint8(0);
  if (!g && performance.now() - lastMove > 600) { // while moving, our own position is the newest
    cur.vis = !!(flags & 2);
    cur.x = dv.getUint16(1, true) / 65535;
    cur.y = dv.getUint16(3, true) / 65535;
    placeCursor();
  }
  if (flags & 12) {
    stats.bytes += buf.byteLength; stats.frames++;
    drawing = drawing.then(() => (flags & 8 ? drawVideo(buf) : drawFrame(buf)));
  }
}

// Update: picture width, height, number of parts, then x, y, w, h, size of each part, then the pictures.
async function drawFrame(buf) {
  try {
    const dv = new DataView(buf), W = dv.getUint16(5, true), H = dv.getUint16(7, true), n = dv.getUint8(9);
    const parts = [];
    for (let i = 0, p = 10, at = 10 + 12 * n; i < n; i++, p += 12) {
      const size = dv.getUint32(p + 8, true);
      parts.push({ x: dv.getUint16(p, true), y: dv.getUint16(p + 2, true),
        w: dv.getUint16(p + 4, true), h: dv.getUint16(p + 6, true), // the JPEG may be smaller than this
        bmp: createImageBitmap(new Blob([new Uint8Array(buf, at, size)]) /* JPEG or WebP */) });
      at += size;
    }
    const bmps = await Promise.all(parts.map((q) => q.bmp));
    setFrameSize(W, H);
    bmps.forEach((bmp, i) => {
      const q = parts[i];
      ctx.drawImage(bmp, q.x, q.y, q.w, q.h);
      bmp.close();
    });
  } catch (err) { console.warn('bad frame', err); }
  send({ t: 'ack' }); // tells the PC there is room for another update
}

function setFrameSize(W, H) {
  if (W !== frameW || H !== frameH) { frameW = cv.width = W; frameH = cv.height = H; layout(); }
}

// While large areas move the PC sends VP8 video instead: picture width, height, number of areas, then
// left, top, right, bottom of each area that changed, 1 for the first frame of a new video, the frame.
let canVideo = false, decoder = null, onDecoded = null, videoFails = 0;
const videoChecked = (async () => {
  try { canVideo = (await VideoDecoder.isConfigSupported({ codec: 'vp8' })).supported; } catch (e) { /* pictures only */ }
})();
async function drawVideo(buf) {
  let frame;
  try {
    const dv = new DataView(buf), W = dv.getUint16(5, true), H = dv.getUint16(7, true), n = dv.getUint8(9), at = 10 + 8 * n;
    const key = dv.getUint8(at) === 1;
    if (key) {
      if (decoder && decoder.state !== 'closed') decoder.close();
      decoder = new VideoDecoder({ output: (f) => { if (onDecoded) onDecoded(f); else f.close(); }, error: (e) => { if (onDecoded) onDecoded(null); console.warn(e); } });
      decoder.configure({ codec: 'vp8', codedWidth: W, codedHeight: H, optimizeForLatency: true });
    }
    frame = await new Promise((done) => {
      const timer = setTimeout(() => done(null), 2000);
      onDecoded = (f) => { clearTimeout(timer); onDecoded = null; done(f); };
      decoder.decode(new EncodedVideoChunk({ type: key ? 'key' : 'delta', timestamp: performance.now() * 1000, data: new Uint8Array(buf, at + 1) }));
    });
    if (!frame) throw new Error('no picture from the video decoder');
    setFrameSize(W, H);
    for (let i = 0, p = 10; i < n; i++, p += 8) {
      const [x0, y0, x1, y1] = [0, 2, 4, 6].map((k) => dv.getUint16(p + k, true));
      ctx.drawImage(frame, x0, y0, x1 - x0, y1 - y0, x0, y0, x1 - x0, y1 - y0);
    }
  } catch (err) { // start over with a full picture; after the second time without video
    console.warn('bad video', err);
    onDecoded = null;
    if (++videoFails > 1) canVideo = false;
    sendCfg();
  }
  if (frame) frame.close();
  send({ t: 'ack' });
}

let unlocking = false;
function setWaiting(text, locked = false) {
  waiting = text;
  $('#wait').hidden = !text;
  $('#wait span').textContent = text;
  $('#unlockBtn').hidden = !locked;
  if (!locked && unlocking) closeAsk(); // somebody unlocked it at the PC
}

// the button lies on the picture, which takes every touch for itself
['touchstart', 'touchmove', 'touchend'].forEach((t) => $('#unlockBtn').addEventListener(t, (e) => e.stopPropagation()));
// GNOME never shares its lock screen, so the password is asked for here and checked by the PC.
// It goes straight to this page's own address, not over the fast route.
$('#unlockBtn').addEventListener('click', async () => {
  if (!window.isSecureContext) return toast('Open the https link to unlock the PC from here');
  let text = 'The password you log in to the PC with.';
  for (;;) {
    unlocking = true;
    const password = await ask({ title: 'Unlock the PC', text, ok: 'Unlock', input: '', secret: true });
    unlocking = false;
    if (!password) return;
    toast('Unlocking…');
    try {
      const r = await fetch('/api/unlock', {
        method: 'POST', headers: { 'X-Token': token, 'X-Device': me, 'Content-Type': 'application/json' },
        body: JSON.stringify({ password }), signal: AbortSignal.timeout(30000),
      });
      if (r.ok) return;
      text = (await r.json()).error;
    } catch (e) { text = 'No answer from the PC. Try again.'; }
  }
});

function onHello(m) {
  info = { ...info, ...m };
  const sel = $('#monitor');
  sel.innerHTML = '';
  m.monitors.forEach((mon) => {
    if (mon.i === 0 && (m.monitors.length <= 2 || !mon.w)) return; // hide "all screens" when useless
    const o = document.createElement('option');
    o.value = mon.i;
    o.textContent = mon.i === 0 ? `All screens (${mon.w}×${mon.h})` : `Screen ${mon.i} (${mon.w}×${mon.h})`;
    sel.appendChild(o);
  });
  if (!m.monitors[S.monitor]) S.monitor = 1;
  sel.value = S.monitor;
  buildKeys();
  if (m.viewOnly) toast('View-only mode: the PC does not accept control');
  document.title = `PhoneDesk · ${m.host}`;
}

setInterval(() => {
  if (allowed) send({ t: 'ping', ts: performance.now() });
  if (allowed) {
    $('#barStat span').textContent = `${stats.rtt} ms`;
    $('#stat').textContent = `${info.host || ''} · ${stats.frames} fps · ${Math.round(stats.bytes / 1024)} KB/s · ${stats.rtt} ms`;
  }
  stats.frames = 0; stats.bytes = 0;
}, 1000);

// ------------------------------------------------------------------ view (fit / zoom / pan)
const view = { z: 1, ox: 0, oy: 0, fitW: 1, fitH: 1, W: 1, H: 1, L: 0, T: 0 };

function layout() {
  // not getBoundingClientRect(): the page may be turned sideways
  Object.assign(view, { W: stage.offsetWidth, H: stage.offsetHeight, L: stage.offsetLeft, T: stage.offsetTop });
  if (!frameW) return;
  const a = frameW / frameH;
  view.fitW = Math.min(view.W, view.H * a);
  view.fitH = view.fitW / a;
  screenEl.style.width = view.fitW + 'px';
  screenEl.style.height = view.fitH + 'px';
  applyView();
}
function clampView() {
  const w = view.fitW * view.z, h = view.fitH * view.z;
  view.ox = w <= view.W ? (view.W - w) / 2 : Math.min(0, Math.max(view.W - w, view.ox));
  view.oy = h <= view.H ? (view.H - h) / 2 : Math.min(0, Math.max(view.H - h, view.oy));
}
function applyView() {
  clampView();
  screenEl.style.transform = `translate(${view.ox}px,${view.oy}px) scale(${view.z})`;
  $('#btnZoom').classList.toggle('on', view.z > 1.01);
  placeCursor();
}
function placeCursor() {
  cursorEl.style.display = cur.vis && frameW ? 'block' : 'none';
  const px = view.ox + cur.x * view.fitW * view.z, py = view.oy + cur.y * view.fitH * view.z;
  cursorEl.style.transform = `translate(${px}px,${py}px)`;
}
function followCursor() { // keep the pointer visible while zoomed in trackpad mode
  if (view.z <= 1.01) return;
  const m = 50, px = view.ox + cur.x * view.fitW * view.z, py = view.oy + cur.y * view.fitH * view.z;
  if (px < m) view.ox += m - px; else if (px > view.W - m) view.ox -= px - (view.W - m);
  if (py < m) view.oy += m - py; else if (py > view.H - m) view.oy -= py - (view.H - m);
  applyView();
}
function toNorm(cx, cy) {
  const clamp = (v) => Math.min(1, Math.max(0, v));
  return {
    x: clamp((cx - view.L - view.ox) / (view.fitW * view.z)),
    y: clamp((cy - view.T - view.oy) / (view.fitH * view.z)),
  };
}
function zoomAt(z, sx, sy) { // sx, sy: stage point that stays put
  z = Math.min(6, Math.max(1, z));
  const px = (sx - view.ox) / view.z, py = (sy - view.oy) / view.z;
  view.z = z; view.ox = sx - px * z; view.oy = sy - py * z;
  applyView();
}

// ------------------------------------------------------------------ sideways (landscape) and the button strip
// A phone held upright gets the whole page turned by 90°, so it also works with rotation locked.
// Full screen can really switch to landscape; that happens with the first tap, where browsers allow it.
const isTouch = matchMedia('(pointer: coarse)').matches;
let rot = false, mini = false, kbOpen = false, kbSeen = false, focusedAt = 0, zoomBefore = 0; // zoomBefore: 0 = not zoomed for typing
const typing = () => document.activeElement && document.activeElement.matches('textarea, input[type=text]');

function arrange() {
  const vv = window.visualViewport, vw = innerWidth, vh = vv && Math.abs(vv.scale - 1) < 0.01 ? Math.round(vv.height) : innerHeight;
  const upright = screen.orientation ? screen.orientation.type.startsWith('portrait') : screen.height > screen.width;
  const whole = upright ? Math.max(screen.width, screen.height) : Math.min(screen.width, screen.height);
  kbOpen = isTouch && typing() && vh < 0.68 * whole; // the phone keyboard covers the rest
  if (kbOpen) kbSeen = true;
  else if (kbSeen && typing() && performance.now() - focusedAt > 900) { document.activeElement.blur(); return; } // closed with "back"
  // Typing happens upright: there the keyboard leaves more room than in a turned page.
  const starting = typing() && performance.now() - focusedAt < 900;
  rot = S.land && isTouch && upright && !kbOpen && !starting;
  const w = rot ? vh : vw, h = rot ? vw : vh, b = document.body;
  b.style.width = w + 'px';
  b.style.height = h + 'px';
  b.style.transform = rot ? `translateX(${vw}px) rotate(90deg)` : '';
  b.classList.toggle('rot', rot);
  b.classList.toggle('wide', rot || !(isTouch ? upright : vh > vw));
  b.classList.toggle('float', !S.pin);
  b.classList.toggle('mini', mini);
  b.classList.toggle('typing', kbOpen);
  $('#pin').checked = S.pin;
  $('#land').checked = S.land;
  layout();
  if (kbOpen && !zoomBefore) { // make small text readable while typing
    zoomBefore = view.z;
    const need = 0.62 / (view.fitW / monW());
    if (frameW && need > view.z) { zoomAt(need, view.ox + cur.x * view.fitW * view.z, view.oy + cur.y * view.fitH * view.z); followCursor(); }
  } else if (!kbOpen && zoomBefore) { view.z = zoomBefore; zoomBefore = 0; applyView(); }
}
window.addEventListener('resize', arrange);
if (window.visualViewport) visualViewport.addEventListener('resize', arrange);
if (screen.orientation) screen.orientation.addEventListener('change', arrange);
document.addEventListener('focusin', () => { if (typing()) { focusedAt = performance.now(); kbSeen = false; arrange(); setTimeout(arrange, 950); } });
document.addEventListener('focusout', () => setTimeout(arrange, 50));

const point = (t) => (rot ? { x: t.clientY, y: innerWidth - t.clientX } : { x: t.clientX, y: t.clientY });

async function goFull() {
  try {
    await document.documentElement.requestFullscreen({ navigationUI: 'hide' });
    if (S.land) await screen.orientation.lock('landscape');
  } catch (e) { return !!document.fullscreenElement; } // iPhone: no full screen, the page stays turned instead
  return true;
}
function firstTap(e) {
  if (e.target.closest && e.target.closest('[data-act="kbd"], #fullBtn, #gate, #dlg, input, textarea')) return;
  removeEventListener('touchend', firstTap, true);
  if (S.land && document.fullscreenEnabled && !document.fullscreenElement) goFull();
}
if (isTouch && !matchMedia('(display-mode: fullscreen)').matches) addEventListener('touchend', firstTap, true);

// Browsers do not scroll panels of a turned page with the finger, so do that here too.
let pan = null;
addEventListener('touchstart', (e) => {
  const el = rot && e.touches.length === 1 && !e.target.closest('input[type=range]') && e.target.closest('.sheet, #termKeys, #bar, .list');
  pan = el ? { el, ...point(e.touches[0]), t: e.timeStamp, vx: 0, vy: 0, on: false } : null;
}, { passive: true });
addEventListener('touchmove', (e) => {
  if (!pan) return;
  const p = point(e.touches[0]), dx = pan.x - p.x, dy = pan.y - p.y, dt = Math.max(1, e.timeStamp - pan.t);
  if (!pan.on && Math.hypot(dx, dy) < 8) return;
  e.preventDefault();
  pan.el.scrollBy(dx, dy);
  Object.assign(pan, p, { t: e.timeStamp, on: true, vx: 0.6 * pan.vx + 0.4 * dx / dt, vy: 0.6 * pan.vy + 0.4 * dy / dt });
}, { passive: false });
addEventListener('touchend', (e) => {
  const m = pan;
  if (!m || !m.on || e.timeStamp - m.t > 60) return;
  const coast = () => { // keeps rolling for a moment, like everywhere else on the phone
    if (pan !== m || Math.hypot(m.vx, m.vy) < 0.03) return;
    m.el.scrollBy(m.vx * 16, m.vy * 16); m.vx *= 0.95; m.vy *= 0.95;
    requestAnimationFrame(coast);
  };
  coast();
});

function setPin(on) { S.pin = on; mini = false; saveS(); arrange(); }
function setMini(on) { mini = on; if (on) closeSheets(); arrange(); }

// ------------------------------------------------------------------ touch gestures
const TAP_MS = 280, TAP_PX = 10, HOLD_MS = 450, SCROLL_STEP = 28;
let g = null;               // gesture in progress
let lastTap = { t: 0, x: 0, y: 0, n: null };
let lastMove = 0;           // when this phone last moved the pointer
let moveQueued = false;

function queueMove() { // at most one move per display frame, always the newest position
  lastMove = performance.now();
  if (moveQueued) return;
  moveQueued = true;
  requestAnimationFrame(flushMove);
}
function flushMove() {
  if (!moveQueued) return;
  moveQueued = false;
  send({ t: 'move', x: cur.x, y: cur.y });
}
function sendAt(o) { // button event at the pointer position the user sees
  flushMove();
  lastMove = performance.now();
  send({ ...o, x: cur.x, y: cur.y });
}

const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
const touchList = (e) => Array.from(e.touches, point);
const buzz = (ms = 15) => navigator.vibrate && navigator.vibrate(ms);
const monW = () => (info.monitors[S.monitor] || { w: 1920 }).w;
const monH = () => (info.monitors[S.monitor] || { h: 1080 }).h;

stage.addEventListener('touchstart', onTouchStart, { passive: false });
stage.addEventListener('touchmove', onTouchMove, { passive: false });
stage.addEventListener('touchend', onTouchEnd, { passive: false });
stage.addEventListener('touchcancel', onTouchEnd, { passive: false });

function onTouchStart(e) {
  e.preventDefault();
  closeSheets();
  hideHint();
  if (!S.pin && !mini && document.body.classList.contains('wide')) setMini(true); // a floating strip makes room
  const p = touchList(e), now = performance.now();
  if (p.length === 1 && !g) {
    g = { kind: 'one', start: now, x0: p[0].x, y0: p[0].y, lx: p[0].x, ly: p[0].y, lt: now,
      moved: false, held: false, dragging: false, scrolling: false, ax: 0, ay: 0 };
    g.timer = setTimeout(onHold, HOLD_MS);
  } else if (p.length >= 2) {
    let start = now;
    if (g && g.kind === 'one') {
      clearTimeout(g.timer);
      if (g.dragging) sendAt({ t: 'up', b: 'left' });
      if (!g.moved) start = g.start;
    }
    const m = mid(p[0], p[1]);
    g = { kind: 'two', start, d0: dist(p[0], p[1]), m0: m, lm: m, z0: view.z, ox0: view.ox, oy0: view.oy,
      moved: false, lock: null, ax: 0, ay: 0 };
  }
}

function onHold() {
  if (!g || g.kind !== 'one' || g.moved) return;
  g.held = true;
  buzz(25);
  if (S.mode === 'trackpad') { // hold = grab: press the button, move to drag
    sendAt({ t: 'down', b: 'left' });
    g.dragging = true;
  }
}

function onTouchMove(e) {
  e.preventDefault();
  if (!g) return;
  const p = touchList(e), now = performance.now();

  if (g.kind === 'one' && p.length === 1) {
    const t = p[0], dx = t.x - g.lx, dy = t.y - g.ly;
    if (!g.moved && Math.hypot(t.x - g.x0, t.y - g.y0) > TAP_PX) {
      g.moved = true;
      clearTimeout(g.timer);
      if (S.mode === 'touch') {
        const n = toNorm(g.x0, g.y0);
        if (g.held) { send({ t: 'down', b: 'left', x: n.x, y: n.y }); g.dragging = true; }
        else { send({ t: 'move', x: n.x, y: n.y }); g.scrolling = true; } // scroll the window under the finger
      }
    }
    if (g.moved) {
      if (S.mode === 'trackpad') {
        const dt = Math.max(1, now - g.lt), speed = Math.hypot(dx, dy) / dt;
        const f = S.speed * (monW() / 1280) * Math.min(3, 0.6 + speed * 0.9); // pointer acceleration
        cur.x = Math.min(1, Math.max(0, cur.x + dx * f / monW()));
        cur.y = Math.min(1, Math.max(0, cur.y + dy * f / monH()));
        cur.vis = true;
        queueMove(); placeCursor(); followCursor();
      } else if (g.dragging) {
        const n = toNorm(t.x, t.y);
        cur.x = n.x; cur.y = n.y; queueMove(); placeCursor();
      } else if (g.scrolling) {
        scrollBy(dx, dy, g);
      }
    }
    g.lx = t.x; g.ly = t.y; g.lt = now;
  } else if (g.kind === 'two' && p.length >= 2) {
    const d = dist(p[0], p[1]), m = mid(p[0], p[1]);
    const pinch = Math.abs(d - g.d0), pan = dist(m, g.m0);
    if (!g.moved && (pinch > 12 || pan > 12)) {
      g.moved = true;
      g.lock = S.mode === 'touch' ? 'pinchpan' : (pinch > pan ? 'pinch' : 'scroll');
    }
    if (g.lock === 'pinch' || g.lock === 'pinchpan') {
      const z = Math.min(6, Math.max(1, g.z0 * d / g.d0));
      const ax = g.m0.x - view.L, ay = g.m0.y - view.T;          // anchor at start midpoint
      const px = (ax - g.ox0) / g.z0, py = (ay - g.oy0) / g.z0;  // content point under it
      const sx = (g.lock === 'pinchpan' ? m.x : g.m0.x) - view.L;
      const sy = (g.lock === 'pinchpan' ? m.y : g.m0.y) - view.T;
      view.z = z; view.ox = sx - px * z; view.oy = sy - py * z;
      applyView();
    } else if (g.lock === 'scroll') {
      scrollBy(m.x - g.lm.x, m.y - g.lm.y, g);
    }
    g.lm = m;
  }
}

function scrollBy(dx, dy, st) { // natural scrolling, like on the phone itself
  st.ay += dy; st.ax += dx;
  const sy = Math.trunc(st.ay / SCROLL_STEP), sx = Math.trunc(st.ax / SCROLL_STEP);
  if (sy || sx) {
    st.ay -= sy * SCROLL_STEP; st.ax -= sx * SCROLL_STEP;
    send({ t: 'scroll', dx: -sx, dy: sy });
  }
}

function onTouchEnd(e) {
  e.preventDefault();
  if (!g) return;
  const now = performance.now(), left = e.touches.length;

  if (g.kind === 'one' && left === 0) {
    clearTimeout(g.timer);
    if (g.dragging) {
      sendAt({ t: 'up', b: 'left' });
    } else if (g.held && !g.moved && S.mode === 'touch') {
      const n = toNorm(g.x0, g.y0);
      send({ t: 'click', b: 'right', x: n.x, y: n.y, mods: takeMods() });
    } else if (!g.moved && now - g.start < TAP_MS) {
      leftTap(g.x0, g.y0, now);
    }
    g = null;
  } else if (g.kind === 'two' && left === 0) {
    if (!g.moved && now - g.start < 400) { // two-finger tap = right-click
      buzz();
      if (S.mode === 'touch') { const n = toNorm(g.m0.x, g.m0.y); send({ t: 'click', b: 'right', x: n.x, y: n.y }); }
      else sendAt({ t: 'click', b: 'right' });
    }
    g = null;
  }
}

function leftTap(x, y, now) {
  const mods = takeMods();
  if (S.mode === 'trackpad') { sendAt({ t: 'click', b: 'left', mods }); return; }
  let n = toNorm(x, y);
  // second tap of a double-tap: reuse the first point so the PC sees a real double-click
  if (now - lastTap.t < 400 && Math.hypot(x - lastTap.x, y - lastTap.y) < 30 && lastTap.n) n = lastTap.n;
  lastTap = { t: now, x, y, n };
  cur.x = n.x; cur.y = n.y; cur.vis = true; placeCursor();
  send({ t: 'click', b: 'left', x: n.x, y: n.y, mods });
}

// Mouse wheel / clicks when opened from a laptop or tablet with a mouse
stage.addEventListener('wheel', (e) => { e.preventDefault(); send({ t: 'scroll', dx: 0, dy: e.deltaY > 0 ? -1 : 1 }); }, { passive: false });
stage.addEventListener('mousedown', (e) => {
  const p = point(e), n = toNorm(p.x, p.y);
  send({ t: 'down', b: ['left', 'middle', 'right'][e.button] || 'left', x: n.x, y: n.y });
});
stage.addEventListener('mouseup', (e) => {
  const p = point(e), n = toNorm(p.x, p.y);
  send({ t: 'up', b: ['left', 'middle', 'right'][e.button] || 'left', x: n.x, y: n.y });
});
stage.addEventListener('mousemove', (e) => {
  if (e.sourceCapabilities && e.sourceCapabilities.firesTouchEvents) return;
  const p = point(e), n = toNorm(p.x, p.y);
  send({ t: 'move', x: n.x, y: n.y });
});
stage.addEventListener('contextmenu', (e) => e.preventDefault());

// ------------------------------------------------------------------ keyboard
// The hidden textarea always holds a small "sentinel" text. After each input we compare old and new
// values and send the difference (backspaces + new text). This works with Gboard / iOS
// autocorrect and word suggestions, which do not send normal key events.
const SENTINEL = '      ';
let prevVal = SENTINEL, composing = false;

function resetKbd() {
  kbd.value = SENTINEL; prevVal = SENTINEL;
  try { kbd.setSelectionRange(SENTINEL.length, SENTINEL.length); } catch (e) { /* ignore */ }
}
resetKbd();

kbd.addEventListener('compositionstart', () => { composing = true; });
kbd.addEventListener('compositionend', () => { composing = false; setTimeout(maybeResetKbd, 0); });
kbd.addEventListener('input', () => {
  const v = kbd.value;
  let i = 0;
  const n = Math.min(v.length, prevVal.length);
  while (i < n && v[i] === prevVal[i]) i++;
  const bs = prevVal.length - i, add = v.slice(i);
  prevVal = v;
  if (bs || add) typed(bs, add);
  maybeResetKbd();
});
function maybeResetKbd() {
  if (composing) return;
  const v = kbd.value;
  if (v.length < SENTINEL.length || v.length > 60 || v.endsWith('\n') || !v.startsWith(SENTINEL)) resetKbd();
}
function typed(bs, add) {
  if (Term.open) return Term.typed(bs, add);
  const mods = activeMods();
  if (mods.length && !bs && add.length === 1) { // e.g. sticky Ctrl + "c"
    send({ t: 'combo', keys: [...mods, add.toLowerCase()] });
    takeMods();
    return;
  }
  send({ t: 'edit', bs, s: add });
}
const KEYDOWN_MAP = {
  ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right', Escape: 'esc', Tab: 'tab',
  Delete: 'delete', Home: 'home', End: 'end', PageUp: 'page_up', PageDown: 'page_down',
};
kbd.addEventListener('keydown', (e) => { // hardware / Bluetooth keyboards
  if (e.isComposing || e.keyCode === 229) return;
  const name = KEYDOWN_MAP[e.key] || (/^F\d{1,2}$/.test(e.key) ? e.key.toLowerCase() : null);
  const mods = [];
  if (e.ctrlKey) mods.push('ctrl');
  if (e.altKey) mods.push('alt');
  if (e.metaKey) mods.push('cmd');
  if (name || (mods.length && e.key.length === 1)) {
    e.preventDefault();
    if (e.shiftKey && (name || mods.length)) mods.push('shift');
    const k = name || e.key.toLowerCase();
    if (Term.open) return Term.key(k, mods);
    send(mods.length ? { t: 'combo', keys: [...mods, k] } : { t: 'key', k });
  }
});

// ------------------------------------------------------------------ keys sheet
const mods = { ctrl: 0, alt: 0, shift: 0, cmd: 0 }; // 0 off, 1 next key only, 2 locked
const activeMods = () => Object.keys(mods).filter((k) => mods[k]);
function takeMods() {
  const list = activeMods();
  for (const k of list) if (mods[k] === 1) mods[k] = 0;
  renderMods();
  return list;
}
function renderMods() {
  document.querySelectorAll('button[data-mod]').forEach((b) => {
    b.classList.toggle('on', mods[b.dataset.mod] > 0);
    b.classList.toggle('locked', mods[b.dataset.mod] === 2);
  });
  const list = activeMods();
  $('#modsBadge').hidden = !list.length;
  $('#modsBadge').textContent = list.map(modLabel).join(' + ') + ' +';
}
function modLabel(m) {
  const mac = info.platform === 'mac';
  return { ctrl: 'Ctrl', alt: mac ? '⌥ Option' : 'Alt', shift: 'Shift', cmd: mac ? '⌘ Cmd' : '⊞ Win' }[m];
}
function pressKey(k) {
  const list = takeMods();
  send(list.length ? { t: 'combo', keys: [...list, k] } : { t: 'key', k });
  buzz(8);
}
function btn(label, fn, extra) {
  const b = document.createElement('button');
  b.textContent = label;
  noFocusSteal(b);
  b.addEventListener('click', fn);
  if (extra) Object.assign(b.dataset, extra);
  return b;
}
function shortcuts() {
  const mac = info.platform === 'mac', M = mac ? 'cmd' : 'ctrl';
  return [
    ['Copy', [M, 'c']], ['Paste', [M, 'v']], ['Cut', [M, 'x']], ['Undo', [M, 'z']],
    ['Redo', mac ? ['cmd', 'shift', 'z'] : ['ctrl', 'y']], ['Select all', [M, 'a']],
    ['Save', [M, 's']], ['Find', [M, 'f']], ['New tab', [M, 't']], ['Close tab', [M, 'w']],
    ['Reopen tab', [M, 'shift', 't']], ['Refresh', mac ? ['cmd', 'r'] : ['f5']],
    ['Switch app', mac ? ['cmd', 'tab'] : ['alt', 'tab']], ['Close app', mac ? ['cmd', 'q'] : ['alt', 'f4']],
    ['Desktop', mac ? ['f11'] : ['cmd', 'd']], [mac ? 'Spotlight' : 'Start menu', mac ? ['cmd', 'space'] : ['cmd']],
    ['Task view', mac ? ['ctrl', 'up'] : ['cmd', 'tab']], ['Explorer', mac ? ['cmd', 'alt', 'space'] : ['cmd', 'e']],
    ['Task manager', mac ? ['cmd', 'alt', 'esc'] : ['ctrl', 'shift', 'esc']],
    ...(info.platform === 'linux' ? [['Terminal on PC', ['ctrl', 'alt', 't']]] : []),
    ['Screenshot', mac ? ['cmd', 'shift', '4'] : ['cmd', 'shift', 's']],
  ];
}
function buildKeys() {
  const modRow = $('#modRow'); modRow.innerHTML = '';
  for (const m of ['ctrl', 'alt', 'shift', 'cmd']) {
    modRow.appendChild(btn(modLabel(m), () => { mods[m] = (mods[m] + 1) % 3; renderMods(); buzz(8); }, { mod: m }));
  }
  const keyGrid = $('#keyGrid'); keyGrid.innerHTML = '';
  [['Esc', 'esc'], ['Tab', 'tab'], ['Enter', 'enter'], ['⌫', 'backspace'], ['Del', 'delete'], ['Space', 'space'],
    ['Home', 'home'], ['End', 'end'], ['PgUp', 'page_up'], ['PgDn', 'page_down'],
    ['←', 'left'], ['↑', 'up'], ['↓', 'down'], ['→', 'right']]
    .forEach(([l, k]) => keyGrid.appendChild(btn(l, () => pressKey(k))));
  const sg = $('#shortcutGrid'); sg.innerHTML = '';
  shortcuts().forEach(([l, keys]) => sg.appendChild(btn(l, () => { send({ t: 'combo', keys }); buzz(8); toast(l); })));
  const mg = $('#mediaGrid'); mg.innerHTML = '';
  [['🔉', 'media_volume_down'], ['🔊', 'media_volume_up'], ['🔇', 'media_volume_mute'],
    ['⏮', 'media_previous'], ['⏯', 'media_play_pause'], ['⏭', 'media_next']]
    .forEach(([l, k]) => mg.appendChild(btn(l, () => pressKey(k))));
  const fg = $('#fnGrid'); fg.innerHTML = '';
  for (let i = 1; i <= 12; i++) fg.appendChild(btn('F' + i, () => pressKey('f' + i)));
  renderMods();
}

// ------------------------------------------------------------------ button strip & sheets
function noFocusSteal(el) { // tapping a button must not close the phone keyboard
  el.addEventListener('mousedown', (e) => e.preventDefault());
  el.addEventListener('pointerdown', (e) => { if (e.pointerType !== 'mouse') e.preventDefault(); });
}
function closeSheets() {
  document.querySelectorAll('.sheet').forEach((s) => { s.hidden = true; });
  document.querySelectorAll('#bar button[data-act]').forEach((b) => { if (b.dataset.act !== 'zoom') b.classList.remove('on'); });
}
// PC, Tools and Settings share one button: a panel with three tabs, opening on the last one used.
const MENU = { pc: '#sheetPc', tools: '#sheetTools', set: '#sheetSet' };
function openMenu(tab) {
  closeSheets();
  S.menuTab = MENU[tab] ? tab : 'pc'; saveS();
  const sheet = $(MENU[S.menuTab]);
  sheet.prepend($('#menuTabs'));
  sheet.hidden = false; sheet.scrollTop = 0;
  document.querySelectorAll('#menuTabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === S.menuTab));
  $('#btnMenu').classList.add('on');
  if (S.menuTab === 'pc') refreshPc();
}
document.querySelectorAll('#menuTabs button').forEach((b) => { noFocusSteal(b); b.addEventListener('click', () => openMenu(b.dataset.tab)); });
function toggleSheet(id, barBtn) {
  const el = $(id), open = el.hidden;
  closeSheets();
  if (open) { el.hidden = false; barBtn.classList.add('on'); }
}
function setMode(m) {
  S.mode = m; saveS();
  $('#btnMode b').textContent = m === 'trackpad' ? '🖱️' : '👆';
  $('#btnMode span').textContent = m === 'trackpad' ? 'Trackpad' : 'Touch';
  document.querySelectorAll('#modeSeg button').forEach((b) => b.classList.toggle('on', b.dataset.mode === m));
  showHint();
}
[['#btnMini', () => setMini(true)], ['#handle', () => setMini(false)]].forEach(([id, fn]) => { noFocusSteal($(id)); $(id).addEventListener('click', fn); });
$('#pin').addEventListener('change', (e) => setPin(e.target.checked));
$('#land').addEventListener('change', (e) => {
  S.land = e.target.checked; saveS();
  if (!S.land && screen.orientation && document.fullscreenElement) screen.orientation.unlock();
  arrange();
});
document.querySelectorAll('#bar button[data-act]').forEach((b) => {
  noFocusSteal(b);
  b.addEventListener('click', () => {
    const act = b.dataset.act;
    if (act === 'mode') { setMode(S.mode === 'trackpad' ? 'touch' : 'trackpad'); toast(S.mode === 'trackpad' ? 'Trackpad mode' : 'Direct touch mode'); }
    else if (act === 'kbd') {
      if (document.activeElement === kbd) kbd.blur();
      else { closeSheets(); resetKbd(); kbd.focus(); }
    } else if (act === 'keys') toggleSheet('#sheetKeys', b);
    else if (act === 'menu') { if (b.classList.contains('on')) closeSheets(); else openMenu(S.menuTab); }
    else if (act === 'term') { closeSheets(); Term.show(); }
    else if (act === 'zoom') {
      if (view.z > 1.01) { view.z = 1; applyView(); }
      else zoomAt(2.5, view.ox + cur.x * view.fitW, view.oy + cur.y * view.fitH);
    }
  });
});
document.querySelectorAll('.sheet button').forEach(noFocusSteal);

const HINTS = {
  trackpad: '<b>Trackpad mode</b>1 finger: move pointer · tap: click<br>2-finger tap: right-click · 2-finger drag: scroll<br>pinch: zoom · press &amp; hold, then move: drag',
  touch: '<b>Direct touch mode</b>tap: click there · swipe: scroll<br>hold: right-click · hold, then move: drag<br>2 fingers: zoom &amp; pan',
};
let hintTimer;
function showHint() {
  const h = $('#hint');
  h.innerHTML = HINTS[S.mode];
  h.classList.remove('gone');
  clearTimeout(hintTimer); hintTimer = setTimeout(hideHint, 6000);
}
function hideHint() { $('#hint').classList.add('gone'); }

// In a turned page browsers read sliders along the wrong axis, so move them ourselves.
document.querySelectorAll('input[type=range]').forEach((el) => {
  const slide = (e) => {
    if (!rot) return;
    e.preventDefault();
    if (e.type === 'touchend') { el.dispatchEvent(new Event('change')); return; }
    const r = el.getBoundingClientRect(), part = (e.touches[0].clientY - r.top) / r.height;
    el.value = +el.min + Math.min(1, Math.max(0, part)) * (el.max - el.min);
    el.dispatchEvent(new Event('input'));
  };
  for (const t of ['touchstart', 'touchmove', 'touchend']) el.addEventListener(t, slide, { passive: false });
});

// settings controls
function bindRange(id, fmt) {
  const el = $('#' + id), out = $('#' + id + 'Out');
  const show = () => { out.textContent = fmt(S[id]); };
  el.value = S[id]; show();
  el.addEventListener('input', () => { S[id] = parseFloat(el.value); show(); });
  el.addEventListener('change', () => { saveS(); if (id !== 'speed') sendCfg(); });
}
bindRange('speed', (v) => v.toFixed(1) + '×');
bindRange('quality', (v) => v + '%');
bindRange('scale', (v) => Math.round(v * 100) + '%');
bindRange('fps', (v) => v);
$('#monitor').addEventListener('change', (e) => { S.monitor = parseInt(e.target.value, 10); saveS(); sendCfg(); });
for (const id of ['video', 'hidePause']) {
  $('#' + id).checked = S[id];
  $('#' + id).addEventListener('change', (e) => { S[id] = e.target.checked; saveS(); sendCfg(); sendPause(); });
}
document.querySelectorAll('#modeSeg button').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
document.querySelectorAll('[data-preset]').forEach((b) => b.addEventListener('click', () => {
  Object.assign(S, PRESETS[b.dataset.preset]); saveS(); sendCfg();
  ['quality', 'scale', 'fps'].forEach((id) => { $('#' + id).value = S[id]; $('#' + id).dispatchEvent(new Event('input')); });
  toast(b.textContent);
}));

// clipboard
$('#clipGet').addEventListener('click', () => {
  if (!info.clipboard) return toast('Clipboard needs "pyperclip" on the PC');
  send({ t: 'clip_get' });
});
$('#clipSet').addEventListener('click', () => {
  if (!info.clipboard) return toast('Clipboard needs "pyperclip" on the PC');
  send({ t: 'clip_set', text: $('#clipText').value }); toast('Copied to PC clipboard');
});
$('#clipType').addEventListener('click', () => {
  const s = $('#clipText').value; if (!s) return;
  send({ t: 'edit', bs: 0, s }); toast('Typed on PC');
});
async function copyOnPhone(text) {
  try { await navigator.clipboard.writeText(text); }
  catch (e) { // plain http: only the old way works
    const ta = document.body.appendChild(Object.assign(document.createElement('textarea'), { value: text }));
    ta.select(); document.execCommand('copy'); ta.remove();
  }
  toast('Copied on phone');
}
$('#clipCopy').addEventListener('click', () => copyOnPhone($('#clipText').value));

// other
$('#fullBtn').addEventListener('click', () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else goFull().then((ok) => ok || toast('Use "Add to Home screen" for full screen'));
});
$('#keyBtn').addEventListener('click', async () => { await askKey(); if (ws) ws.close(); });

let toastTimer;
function toast(msg) {
  const t = $('#toast');
  t.textContent = msg; t.style.whiteSpace = 'pre-line'; t.classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('show'), 1800);
}

// Started from terminal.js, the last script on the page.
async function start() {
  setMode(S.mode);
  buildKeys();
  arrange();
  await videoChecked;
  if (!token) await askKey();
  connect();
}

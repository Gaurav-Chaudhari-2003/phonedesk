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
function askKey() {
  const k = prompt('Enter the access key shown on the PC (the part after k= in the link):', token);
  if (k !== null) { token = keyIn(k) || k.trim(); localStorage.setItem('pd_key', token); }
}
if (!token) askKey();

// ------------------------------------------------------------------ settings
const PRESETS = {
  saver: { quality: 40, scale: 0.4, fps: 8 },
  balanced: { quality: 60, scale: 0.6, fps: 15 },
  sharp: { quality: 80, scale: 1, fps: 20 },
};
const S = Object.assign({ mode: 'trackpad', speed: 1.6, monitor: 1 }, PRESETS.balanced,
  JSON.parse(localStorage.getItem('pd_settings') || '{}'));
const saveS = () => localStorage.setItem('pd_settings', JSON.stringify(S));

// ------------------------------------------------------------------ connection
let ws = null, info = { platform: 'win', monitors: [], viewOnly: false };
let frameW = 0, frameH = 0;
let waiting = '';           // why the PC has no picture right now
let drawing = Promise.resolve(); // frames are drawn strictly one after another
const cur = { x: 0.5, y: 0.5, vis: false };
const stats = { bytes: 0, frames: 0, rtt: 0 };

function send(o) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(o)); }
function sendCfg() { send({ t: 'cfg', quality: S.quality, scale: S.scale, fps: S.fps, monitor: S.monitor }); }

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
  if (!onFast && ws && ws.readyState === 1 && !g && await fastUrl()) ws.close();
}, 15000);

async function connect() {
  const fast = await fastUrl();
  onFast = !!fast;
  let opened = false;
  ws = new WebSocket((fast || location.origin).replace(/^http/, 'ws') + '/ws');
  ws.binaryType = 'arraybuffer';
  ws.onopen = () => { opened = true; if (fast) fastFails = 0; $('#dot').classList.add('on'); send({ t: 'auth', k: token }); sendCfg(); if (Term.open) { send({ t: 'pause', on: true }); Term.reroute(); } };
  ws.onmessage = onMessage;
  ws.onclose = (e) => {
    if (fast && !opened && ++fastFails >= 2) { fastFails = 0; fastRest = Date.now() + 45000; } // use the slow route for a while
    $('#dot').classList.remove('on');
    waiting = '';
    $('#stat').textContent = 'Disconnected, retrying…';
    if (e.code === 4403) { $('#stat').textContent = 'Wrong access key'; askKey(); }
    setTimeout(connect, 1500);
  };
}

function onMessage(e) {
  if (typeof e.data === 'string') {
    const m = JSON.parse(e.data);
    if (m.t === 'hello') { setWaiting(''); onHello(m); }
    else if (m.t === 'features') { info.terminal = m.terminal; $('#btnTerm').hidden = !m.terminal; }
    else if (m.t === 'wait') setWaiting(m.text);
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
  if (flags & 4) {
    stats.bytes += buf.byteLength; stats.frames++;
    drawing = drawing.then(() => drawFrame(buf));
  }
}

// Update: picture width, height, number of parts, then x, y, w, h, size of each part, then the JPEGs.
async function drawFrame(buf) {
  try {
    const dv = new DataView(buf), W = dv.getUint16(5, true), H = dv.getUint16(7, true), n = dv.getUint8(9);
    const parts = [];
    for (let i = 0, p = 10, at = 10 + 12 * n; i < n; i++, p += 12) {
      const size = dv.getUint32(p + 8, true);
      parts.push({ x: dv.getUint16(p, true), y: dv.getUint16(p + 2, true),
        w: dv.getUint16(p + 4, true), h: dv.getUint16(p + 6, true), // the JPEG may be smaller than this
        bmp: createImageBitmap(new Blob([new Uint8Array(buf, at, size)], { type: 'image/jpeg' })) });
      at += size;
    }
    const bmps = await Promise.all(parts.map((q) => q.bmp));
    if (W !== frameW || H !== frameH) { frameW = cv.width = W; frameH = cv.height = H; layout(); }
    bmps.forEach((bmp, i) => {
      const q = parts[i];
      ctx.drawImage(bmp, q.x, q.y, q.w, q.h);
      bmp.close();
    });
  } catch (err) { console.warn('bad frame', err); }
  send({ t: 'ack' }); // tells the PC there is room for another update
}

function setWaiting(text) {
  waiting = text;
  $('#wait').hidden = !text;
  $('#wait').textContent = text;
}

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
  send({ t: 'ping', ts: performance.now() });
  if (ws && ws.readyState === 1) {
    $('#stat').textContent = `${info.host || ''} · ${stats.frames} fps · ${Math.round(stats.bytes / 1024)} KB/s · ${stats.rtt} ms`;
  }
  stats.frames = 0; stats.bytes = 0;
}, 1000);

// ------------------------------------------------------------------ view (fit / zoom / pan)
const view = { z: 1, ox: 0, oy: 0, fitW: 1, fitH: 1, W: 1, H: 1, L: 0, T: 0 };

function layout() {
  const r = stage.getBoundingClientRect();
  Object.assign(view, { W: r.width, H: r.height, L: r.left, T: r.top });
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

window.addEventListener('resize', layout);
if (window.visualViewport) { // keep the screen above the on-screen keyboard
  visualViewport.addEventListener('resize', () => {
    document.body.style.bottom = 'auto';
    document.body.style.height = visualViewport.height + 'px';
    layout();
  });
}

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
const touchList = (e) => Array.from(e.touches, (t) => ({ x: t.clientX, y: t.clientY }));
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
  const n = toNorm(e.clientX, e.clientY);
  send({ t: 'down', b: ['left', 'middle', 'right'][e.button] || 'left', x: n.x, y: n.y });
});
stage.addEventListener('mouseup', (e) => {
  const n = toNorm(e.clientX, e.clientY);
  send({ t: 'up', b: ['left', 'middle', 'right'][e.button] || 'left', x: n.x, y: n.y });
});
stage.addEventListener('mousemove', (e) => {
  if (e.sourceCapabilities && e.sourceCapabilities.firesTouchEvents) return;
  const n = toNorm(e.clientX, e.clientY);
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

// ------------------------------------------------------------------ bottom bar & sheets
function noFocusSteal(el) { // tapping a button must not close the phone keyboard
  el.addEventListener('mousedown', (e) => e.preventDefault());
  el.addEventListener('pointerdown', (e) => { if (e.pointerType !== 'mouse') e.preventDefault(); });
}
function closeSheets() {
  document.querySelectorAll('.sheet').forEach((s) => { s.hidden = true; });
  document.querySelectorAll('#bar button[data-act="keys"],#bar button[data-act="more"]').forEach((b) => b.classList.remove('on'));
}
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
document.querySelectorAll('#bar button').forEach((b) => {
  noFocusSteal(b);
  b.addEventListener('click', () => {
    const act = b.dataset.act;
    if (act === 'mode') { setMode(S.mode === 'trackpad' ? 'touch' : 'trackpad'); toast(S.mode === 'trackpad' ? 'Trackpad mode' : 'Direct touch mode'); }
    else if (act === 'kbd') {
      if (document.activeElement === kbd) kbd.blur();
      else { closeSheets(); resetKbd(); kbd.focus(); }
    } else if (act === 'keys') toggleSheet('#sheetKeys', b);
    else if (act === 'more') toggleSheet('#sheetMore', b);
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
  const portrait = innerHeight > innerWidth;
  h.innerHTML = HINTS[S.mode] + (portrait ? '<br><i>Tip: turn the phone sideways for a bigger view</i>' : '');
  h.classList.remove('gone');
  clearTimeout(hintTimer); hintTimer = setTimeout(hideHint, 6000);
}
function hideHint() { $('#hint').classList.add('gone'); }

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
document.querySelectorAll('#modeSeg button').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
document.querySelectorAll('[data-preset]').forEach((b) => b.addEventListener('click', () => {
  Object.assign(S, PRESETS[b.dataset.preset]); saveS(); sendCfg();
  ['quality', 'scale', 'fps'].forEach((id) => { $('#' + id).value = S[id]; $('#' + id).dispatchEvent(new Event('input')); });
  toast(b.textContent);
}));

// files
$('#uploadBtn').addEventListener('click', () => $('#fileInput').click());
$('#fileInput').addEventListener('change', (e) => {
  const files = Array.from(e.target.files);
  if (!files.length) return;
  const fd = new FormData();
  files.forEach((f) => fd.append('file', f, f.name));
  const xhr = new XMLHttpRequest(), prog = $('#uploadProg');
  prog.hidden = false; prog.firstElementChild.style.width = '0';
  xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) prog.firstElementChild.style.width = (100 * ev.loaded / ev.total) + '%'; };
  xhr.onload = () => {
    prog.hidden = true;
    if (xhr.status === 200) { const r = JSON.parse(xhr.responseText); toast(`Saved ${r.saved.length} file(s) to\n${r.dir}`); }
    else toast('Upload failed (' + xhr.status + ')');
  };
  xhr.onerror = () => { prog.hidden = true; toast('Upload failed'); };
  xhr.open('POST', '/upload');
  xhr.setRequestHeader('X-Token', token);
  xhr.send(fd);
  e.target.value = '';
});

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
  const d = document.documentElement;
  if (document.fullscreenElement) document.exitFullscreen();
  else if (d.requestFullscreen) d.requestFullscreen().catch(() => toast('Use "Add to Home screen" for full screen'));
  else toast('Use "Add to Home screen" for full screen');
});
$('#lockBtn').addEventListener('click', () => { if (confirm('Lock the PC? You will need to unlock it at the PC itself before you can control it again.')) send({ t: 'lock' }); });
$('#keyBtn').addEventListener('click', () => { askKey(); if (ws) ws.close(); });

let toastTimer;
function toast(msg) {
  const t = $('#toast');
  t.textContent = msg; t.style.whiteSpace = 'pre-line'; t.classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('show'), 1800);
}

// Started from terminal.js, the last script on the page.
function start() {
  setMode(S.mode);
  buildKeys();
  layout();
  connect();
}

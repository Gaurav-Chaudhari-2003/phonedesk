'use strict';
/* Terminal panel: a shell on the PC, drawn by xterm.js. Typing goes through the same hidden
   textarea as in app.js, because that one copes with phone keyboards and their suggestions. */

const Term = {
  open: false,
  ws: null,
  x: null, // xterm.js instance
  fit: null,
  replaying: false,
  tab: 1,
  size: parseInt(localStorage.getItem('pd_term_size') || '13', 10),

  async show() {
    this.open = true;
    $('#term').hidden = false;
    send({ t: 'pause', on: true }); // no screen pictures while nobody sees them
    if (!this.x) {
      try { await this.load(); } catch (e) { this.hide(); return toast('Could not load the terminal, try again'); }
    }
    if (!this.open) return; // closed while loading
    this.refit();
    this.connect();
    this.focus();
  },

  hide() {
    this.open = false;
    $('#term').hidden = true;
    kbd.blur();
    resetKbd();
    takeMods();
    if (this.ws) this.ws.close();
    send({ t: 'pause', on: false });
  },

  async load() { // only fetched when the terminal is first used
    const base = '/static/vendor/xterm/', v = '?v=6.0.0';
    const add = (tag, props) => new Promise((ok, bad) => {
      document.head.appendChild(Object.assign(document.createElement(tag), props, { onload: ok, onerror: bad }));
    });
    await Promise.all([
      add('link', { rel: 'stylesheet', href: base + 'xterm.css' + v }),
      window.Terminal || add('script', { src: base + 'xterm.js' + v }),
      window.FitAddon || add('script', { src: base + 'addon-fit.js' + v }),
    ]);
    const x = new Terminal({
      fontSize: this.size, cursorBlink: true, scrollback: 5000,
      fontFamily: 'ui-monospace, Menlo, "Roboto Mono", "DejaVu Sans Mono", monospace',
      theme: { background: '#0b0d12', foreground: '#e8ebf1' },
    });
    this.fit = new FitAddon.FitAddon();
    x.loadAddon(this.fit);
    x.open($('#termBox'));
    x.textarea.disabled = true; // would fight with our own textarea for the phone keyboard
    x.onData((s) => { if (!this.replaying) this.input(s); }); // pastes, and answers to programs
    x.onResize(() => this.sendSize());
    new ResizeObserver(() => this.refit()).observe($('#termBox'));
    this.x = x;
    this.touch($('#termBox'));
  },

  refit() { if (this.open && this.x) this.fit.fit(); },
  focus() { if (document.activeElement !== kbd) { resetKbd(); kbd.focus({ preventScroll: true }); } },
  send(o) { if (this.ws && this.ws.readyState === 1) this.ws.send(JSON.stringify(o)); },
  sendSize() { this.send({ t: 'size', cols: this.x.cols, rows: this.x.rows }); },
  input(s) {
    if (!this.ws || this.ws.readyState !== 1) return toast('Not connected yet');
    this.send({ t: 'in', s });
  },

  connect() {
    if (!this.x || (this.ws && this.ws.readyState <= 1)) return;
    // same route (fast or slow) as the screen connection uses right now
    const base = ws && ws.readyState === 1 ? new URL(ws.url).origin : location.origin.replace(/^http/, 'ws');
    const sock = this.ws = new WebSocket(base + '/term');
    sock.binaryType = 'arraybuffer';
    sock.onopen = async () => {
      sock.send(JSON.stringify({ ...await hello(), tab: this.tab }));
      $('#termDot').classList.add('on');
      this.sendSize();
    };
    sock.onmessage = (e) => {
      if (typeof e.data === 'string') {
        const m = JSON.parse(e.data), t = m.t;
        if (t === 'tabs') this.showTabs(m.list);
        else if (t === 'exit') {
          const other = this.tabs.find((n) => n !== this.tab);
          if (other) this.go(other);
          else { this.x.reset(); this.hide(); toast('Terminal closed'); }
        }
        else if (t === 'off') { this.hide(); toast('The terminal is turned off on the PC'); }
        return;
      }
      const data = new Uint8Array(e.data, 1);
      const done = () => sock.readyState === 1 && sock.send(JSON.stringify({ t: 'ack', n: data.length }));
      if (new Uint8Array(e.data, 0, 1)[0] === 1) { // everything so far: draw it again from scratch
        this.replaying = true;
        this.x.reset();
        this.x.write(data, () => { this.replaying = false; done(); });
      } else this.x.write(data, done);
    };
    sock.onclose = (e) => {
      if (this.ws !== sock) return;
      $('#termDot').classList.remove('on');
      if (this.open && e.code !== 4403 && e.code !== 4404) setTimeout(() => { if (this.open) this.connect(); }, 1500);
    };
  },

  // ---- tabs: every tab is a shell of its own that keeps running on the PC
  tabs: [],
  showTabs(list) {
    this.tabs = list;
    const row = $('#termTabs');
    row.innerHTML = '';
    for (const n of list) {
      const b = row.appendChild(btn(n === this.tab ? `${n} ✕` : `${n}`, async () => {
        if (n !== this.tab) this.go(n);
        else if (await ask({ title: `Close terminal ${n}?`, text: 'Programs that run in it are stopped.', ok: 'Close' })) this.send({ t: 'end' });
      }));
      b.classList.toggle('on', n === this.tab);
    }
    const free = [1, 2, 3, 4, 5, 6].find((n) => !list.includes(n));
    if (free) row.appendChild(btn('+', () => this.go(free)));
  },
  go(tab) {
    this.tab = tab;
    const old = this.ws;
    this.ws = null;
    if (old) old.close();
    this.x.reset();
    this.connect();
    this.focus();
  },

  reroute() { // the screen connection moved to another address: follow it
    if (this.ws && this.ws.readyState <= 1 && new URL(this.ws.url).origin !== new URL(ws.url).origin) this.ws.close();
  },

  // ---- input
  typed(bs, add) { // from the phone keyboard: characters to delete, then new text
    const list = add ? takeMods() : [];
    if (list.length && [...add].length === 1) return this.key(add, list);
    this.input('\x7f'.repeat(bs) + add.replace(/\n/g, '\r'));
  },
  key(name, list = []) {
    const app = this.x.modes.applicationCursorKeysMode, has = (m) => list.includes(m);
    const mod = 1 + (has('shift') ? 1 : 0) + (has('alt') ? 2 : 0) + (has('ctrl') ? 4 : 0);
    const letter = { up: 'A', down: 'B', right: 'C', left: 'D', home: 'H', end: 'F' }[name];
    const tilde = { delete: 3, page_up: 5, page_down: 6 }[name];
    let s;
    if (letter) s = mod > 1 ? `\x1b[1;${mod}${letter}` : (app ? '\x1bO' : '\x1b[') + letter;
    else if (tilde) s = mod > 1 ? `\x1b[${tilde};${mod}~` : `\x1b[${tilde}~`;
    else if (name === 'tab') s = has('shift') ? '\x1b[Z' : '\t';
    else {
      s = { esc: '\x1b', enter: '\r', space: ' ' }[name] || name;
      if (s.length > 1) return; // keys that mean nothing here, like F5
      if (has('shift')) s = s.toUpperCase();
      if (has('ctrl')) s = String.fromCharCode(s.toUpperCase().charCodeAt(0) & 31);
      if (has('alt')) s = '\x1b' + s;
    }
    this.input(s);
  },

  // ---- touch: swipe scrolls, tap opens the keyboard
  touch(box) {
    let y = 0, rest = 0, moved = false;
    box.addEventListener('touchstart', (e) => { y = point(e.touches[0]).y; rest = 0; moved = false; }, { passive: true });
    box.addEventListener('touchmove', (e) => {
      e.preventDefault();
      e.stopPropagation();
      const now = point(e.touches[0]).y, row = box.clientHeight / this.x.rows;
      rest += y - now;
      y = now;
      if (Math.abs(rest) > 8) moved = true;
      const lines = Math.trunc(rest / row);
      if (!lines) return;
      rest -= lines * row;
      if (this.x.buffer.active.type === 'alternate') { // less, vim, ...: they scroll themselves
        for (let i = 0; i < Math.abs(lines); i++) this.key(lines > 0 ? 'down' : 'up');
      } else this.x.scrollLines(lines);
    }, { passive: false, capture: true });
    box.addEventListener('touchend', (e) => {
      e.preventDefault(); // no emulated mouse events: they would move the focus to xterm
      if (!moved) this.focus();
    }, { passive: false, capture: true });
    box.addEventListener('mouseup', () => { if (!this.x.hasSelection()) this.focus(); });
  },

  copyText() { // the selection, or else everything that is on the screen
    if (this.x.hasSelection()) return this.x.getSelection();
    const b = this.x.buffer.active, lines = [];
    for (let i = 0; i < this.x.rows; i++) {
      const line = b.getLine(b.viewportY + i);
      if (!line) continue;
      const text = line.translateToString(true);
      if (line.isWrapped && lines.length) lines[lines.length - 1] += text;
      else lines.push(text);
    }
    return lines.join('\n').trimEnd();
  },

  zoom(step) {
    this.size = Math.min(24, Math.max(8, this.size + step));
    localStorage.setItem('pd_term_size', this.size);
    this.x.options.fontSize = this.size;
    this.refit();
  },
};

$('#termClose').addEventListener('click', () => Term.hide());
$('#termSmaller').addEventListener('click', () => Term.zoom(-1));
$('#termBigger').addEventListener('click', () => Term.zoom(1));
$('#termCopy').addEventListener('click', () => { copyOnPhone(Term.copyText()); });
$('#termPaste').addEventListener('click', async () => {
  try { Term.x.paste(await navigator.clipboard.readText()); }
  catch (e) { toast('The browser blocked this. Use the clipboard button of your phone keyboard'); }
});
(() => {
  const row = $('#termKeys');
  const add = (label, fn, extra) => row.appendChild(btn(label, () => { buzz(8); fn(); }, extra));
  add('Ctrl', () => { mods.ctrl = (mods.ctrl + 1) % 3; renderMods(); }, { mod: 'ctrl' });
  add('Alt', () => { mods.alt = (mods.alt + 1) % 3; renderMods(); }, { mod: 'alt' });
  add('^C', () => Term.input('\x03'));
  for (const [label, k] of [['Esc', 'esc'], ['Tab', 'tab'], ['↑', 'up'], ['↓', 'down'], ['←', 'left'], ['→', 'right'],
    ['Home', 'home'], ['End', 'end'], ['PgUp', 'page_up'], ['PgDn', 'page_down']]) {
    add(label, () => Term.key(k, takeMods()));
  }
  for (const c of ['|', '/', '-', '~', '*', '&', '>', '$', '"', "'"]) add(c, () => Term.input(c));
  add('^D', () => Term.input('\x04'));
  add('^Z', () => Term.input('\x1a'));
})();
document.querySelectorAll('#term header button').forEach(noFocusSteal);

start();

'use strict';
/* The PC panel (state, sound, own buttons, apps, power) and the list of files on the PC. */

const onPc = {
  status(m) { showStatus(m); },
  buttons(m) { showButtons(m); },
  apps(m) { apps = m.items; showApps(); },
  ls(m) { showFolder(m); },
  media(m) { showMedia(m); },
  error(m) { toast(m.text); },
  ticket(m) { // a plain download, so that the phone's own download manager takes over
    const a = document.createElement('a');
    a.href = new URL(ws.url).origin.replace(/^ws/, 'http') + '/download/' + m.id;
    a.download = m.name;
    document.body.appendChild(a); a.click(); a.remove();
    toast(`Downloading ${m.name}`);
  },
};

// ------------------------------------------------------------------ state of the PC
const gb = (n) => (n / 2 ** 30).toFixed(1);
function bytes(n) { return n < 1024 ? `${n} B` : n < 2 ** 20 ? `${Math.round(n / 1024)} KB` : n < 2 ** 30 ? `${(n / 2 ** 20).toFixed(1)} MB` : `${gb(n)} GB`; }
function refreshPc() {
  if ($('#sheetPc').hidden) return;
  send({ t: 'status' });
  send({ t: 'media' });
  send({ t: 'buttons' });
  if (!apps) send({ t: 'apps' });
}
setInterval(() => { if (!$('#sheetPc').hidden && allowed) { send({ t: 'status' }); if (!sliding) send({ t: 'media' }); } }, 2000);

// ------------------------------------------------------------------ what plays on the PC
let sliding = false;
function showMedia(m) {
  const box = $('#nowPlaying');
  box.textContent = m.title ? `${m.playing ? '▶' : '⏸'} ${m.title}` : (m.player ? 'Nothing is playing' : 'Media keys (no player found)');
  if (m.artist) box.appendChild(Object.assign(document.createElement('small'), { textContent: m.artist }));
  $('#playBtn').textContent = m.playing ? '⏸' : '▶';
  const hasVol = m.volume !== null && m.volume !== undefined;
  $('#volume').hidden = !hasVol;
  if (hasVol && !sliding) $('#volume').value = m.volume;
  $('#muteBtn').textContent = m.muted ? '🔇' : '🔊';
  $('#mediaBox .vol').classList.toggle('keys', !hasVol);
  if (!hasVol && !$('#volDown')) { // no volume level from this PC: louder / quieter keys instead
    const down = btn('🔉', () => send({ t: 'media_do', do: 'quieter' }));
    down.id = 'volDown';
    $('#mediaBox .vol').append(down, btn('🔊', () => send({ t: 'media_do', do: 'louder' })));
  }
}
document.querySelectorAll('[data-media]').forEach((b) => b.addEventListener('click', () => { send({ t: 'media_do', do: b.dataset.media }); buzz(8); }));
$('#volume').addEventListener('input', () => { sliding = true; });
$('#volume').addEventListener('change', (e) => { sliding = false; send({ t: 'media_do', do: 'volume', value: parseFloat(e.target.value) }); });

const rate = (n) => (n === undefined ? '…' : n < 1024 ? `${n} B/s` : n < 2 ** 20 ? `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB/s` : `${(n / 2 ** 20).toFixed(1)} MB/s`);
const per = (n) => (n === undefined ? '' : `${n} packets/s`);
function showStatus(m) {
  const box = $('#pcStat'), h = Math.floor(m.up / 3600);
  box.innerHTML = '';
  const tile = (label, value, warn, sub) => {
    const d = box.appendChild(document.createElement('div')), s = document.createElement('small');
    s.textContent = label;
    d.append(s, value);
    if (sub) d.appendChild(Object.assign(document.createElement('small'), { textContent: sub }));
    d.classList.toggle('warn', !!warn);
  };
  if (m.cpu === undefined) return tile('State', 'Needs "psutil" on the PC');
  tile('CPU', `${Math.round(m.cpu)}%`, m.cpu > 90);
  if (m.temp) tile('Temperature', `${m.temp} °C`, m.temp > 85);
  tile('Memory', `${gb(m.memUsed)} / ${gb(m.memTotal)} GB`, m.mem > 90);
  if (m.battery !== undefined) tile('Battery', `${m.battery}%${m.plugged ? ' ⚡' : ''}`, m.battery < 20 && !m.plugged);
  tile('⬇ Network in', rate(m.netDown), false, per(m.pktIn));
  tile('⬆ Network out', rate(m.netUp), false, per(m.pktOut));
  tile('Disk read', rate(m.diskRead), false, m.diskWrite === undefined ? '' : `write ${rate(m.diskWrite)}`);
  tile('Free disk', `${gb(m.diskFree)} GB`, m.disk > 92);
  tile('Running for', h ? `${h} h ${Math.floor(m.up / 60) % 60} min` : `${Math.floor(m.up / 60)} min`);
  if (m.pdMem) {
    tile('PhoneDesk itself', `${m.pdCpu === undefined ? '…' : m.pdCpu}% CPU · ${Math.round(m.pdMem / 2 ** 20)} MB`, false, `Sending ${rate(m.pdSent)} to the phones`);
    box.lastChild.classList.add('full');
  }
}

// ------------------------------------------------------------------ own buttons, apps, power
let apps = null;
const recent = JSON.parse(localStorage.getItem('pd_apps') || '[]');

function showButtons(m) {
  const box = $('#myGrid');
  box.innerHTML = '';
  for (const name of m.items) {
    const b = box.appendChild(btn(name, () => { if (!held) { send({ t: 'run', name }); toast(`${name}: started`); } }));
    let timer, held = false;
    b.addEventListener('contextmenu', (e) => e.preventDefault());
    b.addEventListener('touchstart', () => {
      held = false;
      timer = setTimeout(async () => {
        held = true;
        buzz(25);
        if (m.edit && await ask({ title: `Delete the button "${name}"?`, ok: 'Delete' })) send({ t: 'button_del', name });
      }, 600);
    }, { passive: true });
    for (const t of ['touchend', 'touchmove', 'touchcancel']) b.addEventListener(t, () => clearTimeout(timer), { passive: true });
  }
  if (!m.edit) return;
  box.appendChild(btn('＋ Add', async () => {
    const cmd = await ask({ title: 'New button', text: 'Which command should it run on the PC? For example: firefox https://youtube.com', ok: 'Next', input: '' });
    if (!cmd) return;
    const name = await ask({ title: 'New button', text: 'What should be written on it? To delete it later, hold it down.', ok: 'Add', input: cmd.slice(0, 20) });
    if (name) send({ t: 'button_add', name, cmd });
  }));
}

function showApps() {
  const find = $('#appFind').value.trim().toLowerCase(), box = $('#appGrid');
  box.innerHTML = '';
  const rank = (a) => { const i = recent.indexOf(a.id); return i < 0 ? 99 : i; };
  const list = (apps || []).filter((a) => a.n.toLowerCase().includes(find)).sort((a, b) => rank(a) - rank(b));
  for (const a of list) {
    box.appendChild(btn(a.n, () => {
      send({ t: 'app', id: a.id });
      toast(`Opening ${a.n}`);
      recent.splice(0, 9, ...[a.id, ...recent.filter((x) => x !== a.id)].slice(0, 6)); // last used ones come first
      localStorage.setItem('pd_apps', JSON.stringify(recent));
      closeSheets();
      showApps();
    }));
  }
}
$('#appFind').addEventListener('input', showApps);

const POWER = {
  lock: ['Lock the PC?', 'Somebody has to unlock it at the PC before you can control it again.', 'Lock'],
  sleep: ['Put the PC to sleep?', 'Somebody has to wake it up at the PC before you can connect again.', 'Sleep'],
  restart: ['Restart the PC?', 'Unsaved work is lost. Afterwards somebody has to log in at the PC before you can connect again.', 'Restart'],
  shutdown: ['Shut down the PC?', 'Unsaved work is lost. You cannot switch it on again from here.', 'Shut down'],
};
document.querySelectorAll('[data-power]').forEach((b) => b.addEventListener('click', async () => {
  const name = b.dataset.power, [title, text, ok] = POWER[name];
  if (await ask({ title, text, ok })) send(name === 'lock' ? { t: 'lock' } : { t: 'power', name });
}));

// ------------------------------------------------------------------ files on the PC
let folder = ''; // the one shown last
function showFolder(m) {
  const box = $('#fileList');
  if (m.error) return toast(m.error);
  folder = m.path;
  $('#sheetFiles').scrollTop = 0;
  $('#filePath').textContent = m.path ? `📁 ${m.path}` : '📁 Home';
  $('#fileUp').hidden = !m.path;
  $('#fileUp').onclick = () => send({ t: 'ls', path: m.path.split('/').slice(0, -1).join('/') });
  $('#fileHere').onclick = () => { uploadTo = m.path; $('#fileInput').click(); };
  $('#fileZip').onclick = () => { send({ t: 'get', path: m.path }); toast('Packing the folder…'); };
  box.innerHTML = '';
  for (const f of m.items) {
    const path = (m.path ? m.path + '/' : '') + f.n;
    const row = box.appendChild(btn('', () => send({ t: f.d ? 'ls' : 'get', path })));
    const txt = document.createElement('div'), sub = document.createElement('small');
    row.className = 'phone';
    txt.textContent = (f.d ? '📁 ' : '📄 ') + f.n;
    if (!f.d) { sub.textContent = `${bytes(f.s)} · ${ago(f.m)}`; txt.appendChild(sub); }
    row.appendChild(txt);
  }
  if (!m.items.length) box.textContent = 'This folder is empty';
  else if (m.more) box.append('Only the first 500 are shown');
}
$('#filesBtn').addEventListener('click', () => {
  closeSheets();
  $('#sheetFiles').hidden = false;
  if (info.viewOnly) return toast('Not possible in view-only mode');
  send({ t: 'ls', path: folder });
});

// ------------------------------------------------------------------ sound of the PC
const Sound = {
  ctx: null, ws: null, on: false, next: 0, dec: null,

  async toggle() {
    this.on = !this.on;
    this.show();
    if (!this.on) { if (this.ws) this.ws.close(); if (this.ctx) this.ctx.suspend(); return; }
    this.ctx = this.ctx || new AudioContext({ latencyHint: 'interactive', sampleRate: 48000 });
    this.ctx.resume();
    this.connect();
  },
  show() {
    $('#soundBtn').textContent = this.on ? '🔊 Stop the PC\'s sound here' : '🔈 Play the PC\'s sound here';
  },

  async connect() {
    const config = { codec: 'opus', sampleRate: 48000, numberOfChannels: 2 };
    let opus = false;
    try { opus = (await AudioDecoder.isConfigSupported(config)).supported; } catch (e) { /* plain samples then */ }
    const base = ws && ws.readyState === 1 ? new URL(ws.url).origin : location.origin.replace(/^http/, 'ws');
    const sock = this.ws = new WebSocket(base + '/sound');
    sock.binaryType = 'arraybuffer';
    sock.onopen = async () => sock.send(JSON.stringify({ ...await hello(), codec: opus ? 'opus' : 'pcm' }));
    if (opus) {
      this.dec = new AudioDecoder({ output: (d) => this.playDecoded(d), error: () => sock.close() });
      this.dec.configure(config);
    }
    let n = 0;
    sock.onmessage = (e) => {
      if (opus) {
        if (this.dec.state === 'configured') this.dec.decode(new EncodedAudioChunk({ type: 'key', timestamp: 20000 * n++, data: e.data }));
      } else {
        const s = new Int16Array(e.data), b = this.ctx.createBuffer(2, s.length / 2, 24000);
        for (let c = 0; c < 2; c++) { const d = b.getChannelData(c); for (let i = 0; i < d.length; i++) d[i] = s[2 * i + c] / 32768; }
        this.play(b);
      }
    };
    sock.onclose = () => setTimeout(() => { if (this.on && this.ws === sock) this.connect(); }, 1500);
  },

  playDecoded(d) {
    const b = this.ctx.createBuffer(d.numberOfChannels, d.numberOfFrames, d.sampleRate);
    for (let c = 0; c < d.numberOfChannels; c++) d.copyTo(b.getChannelData(c), { planeIndex: c, format: 'f32-planar' });
    d.close();
    this.play(b);
  },
  play(b) { // one after the other, a moment ahead of time; after a hiccup skip instead of lagging behind
    const now = this.ctx.currentTime;
    if (this.next < now) this.next = now + 0.1;
    if (this.next > now + 0.4) return;
    const src = this.ctx.createBufferSource();
    src.buffer = b;
    src.connect(this.ctx.destination);
    src.start(this.next);
    this.next += b.duration;
  },
};
$('#soundBtn').addEventListener('click', () => Sound.toggle());
document.querySelectorAll('#sheetPc button, #sheetFiles button').forEach(noFocusSteal);

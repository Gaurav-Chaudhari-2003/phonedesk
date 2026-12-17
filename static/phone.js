'use strict';
/* From the phone to the PC: files and folders, things shared from other apps, the microphone and the camera. */

const Phone = {
  features(m) {
    $('#micBtn').hidden = !m.mic;
    $('#camRow').hidden = !m.camera;
    const need = (m.mic || m.camera) && !window.isSecureContext;
    $('#devNote').textContent = need ? 'Microphone and camera work only with the https link ("From ANY network").' : '';
    if (allowed && sharedWaiting) sendShared();
  },
};

// ------------------------------------------------------------------ sending files
// to: folder on the PC (inside the shared folder), or undefined for the usual upload folder
let uploadTo;
function upload(files, to) {
  if (!files.length) return;
  const fd = new FormData();
  files.forEach((f) => fd.append('file', f, f.webkitRelativePath || f.name)); // a folder keeps its inside folders
  const xhr = new XMLHttpRequest(), prog = $('#uploadProg');
  prog.hidden = false; prog.firstElementChild.style.width = '0';
  toast(`Sending ${files.length} file(s)…`);
  xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) prog.firstElementChild.style.width = (100 * ev.loaded / ev.total) + '%'; };
  xhr.onload = () => {
    prog.hidden = true;
    if (xhr.status === 200) {
      const r = JSON.parse(xhr.responseText);
      toast(`Saved ${r.saved.length} file(s) to\n${r.dir}`);
      if (to !== undefined && !$('#sheetFiles').hidden) send({ t: 'ls', path: to }); // show them
    } else toast('Sending failed (' + xhr.status + ')');
  };
  xhr.onerror = () => { prog.hidden = true; toast('Sending failed'); };
  xhr.open('POST', '/upload' + (to !== undefined ? '?to=' + encodeURIComponent(to) : ''));
  xhr.setRequestHeader('X-Token', token);
  xhr.setRequestHeader('X-Device', me);
  xhr.send(fd);
}
$('#uploadBtn').addEventListener('click', () => { uploadTo = undefined; $('#fileInput').click(); });
$('#folderBtn').addEventListener('click', () => {
  if (!('webkitdirectory' in $('#folderInput'))) return toast('This browser cannot pick a folder. Pick the files instead.');
  uploadTo = undefined; $('#folderInput').click();
});
for (const id of ['#fileInput', '#folderInput']) {
  $(id).addEventListener('change', (e) => { upload(Array.from(e.target.files), uploadTo); e.target.value = ''; });
}

// ------------------------------------------------------------------ "Share → PhoneDesk" from other apps
// sw.js keeps what was shared; here it goes to the PC once this phone is connected.
let sharedWaiting = new URLSearchParams(location.search).get('share');
if (sharedWaiting !== null) history.replaceState(null, '', location.pathname);
async function sendShared() {
  const what = sharedWaiting;
  sharedWaiting = null;
  if (what !== '1') return toast('To share to PhoneDesk, install it first:\nbrowser menu → "Install app" or "Add to Home screen"');
  try {
    const cache = await caches.open('pd-share'), info = await (await cache.match('/shared/info')).json();
    const files = [];
    for (let i = 0; i < info.files; i++) {
      const r = await cache.match(`/shared/${i}`);
      if (r) files.push(new File([await r.blob()], decodeURIComponent(r.headers.get('X-Name')), { type: r.headers.get('Content-Type') }));
    }
    for (const key of await cache.keys()) await cache.delete(key);
    if (files.length) upload(files);
    if (info.text) {
      $('#clipText').value = info.text;
      closeSheets(); $('#sheetTools').hidden = false;
      toast('Shared text: send it to the PC clipboard or type it on the PC');
    }
  } catch (e) { toast('Could not read what was shared'); }
}
if ('serviceWorker' in navigator && window.isSecureContext) navigator.serviceWorker.register('/sw.js').catch(() => {});

// ------------------------------------------------------------------ microphone and camera
// Each has its own connection to /device; the PC offers it as a device only while that is open.
function deviceSocket(kind, extra, onReady, onEnd) {
  const base = ws && ws.readyState === 1 ? new URL(ws.url).origin : location.origin.replace(/^http/, 'ws');
  const sock = new WebSocket(base + '/device');
  sock.binaryType = 'arraybuffer';
  sock.onopen = async () => sock.send(JSON.stringify({ ...await hello(), kind, ...extra }));
  sock.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.t === 'ready') onReady();
    else if (m.t === 'error') toast(m.text);
  };
  sock.onclose = () => onEnd(sock);
  return sock;
}
function secureCheck() {
  if (window.isSecureContext && navigator.mediaDevices) return true;
  toast('This needs the https link ("From ANY network").');
  return false;
}

const Mic = {
  on: false, sock: null, stream: null, ctx: null, enc: null,

  async toggle() { if (this.on) this.stop(); else await this.start(); },
  show() { $('#micBtn').textContent = this.on ? '🎤 Stop the microphone (the PC hears this phone)' : '🎤 Use this phone as the PC\'s microphone'; $('#micBtn').classList.toggle('on', this.on); },

  async start() {
    if (!secureCheck()) return;
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    } catch (e) { return toast('No microphone: ' + e.message); }
    const config = { codec: 'opus', sampleRate: 48000, numberOfChannels: 1, bitrate: 32000 };
    let opus = false;
    try { opus = (await AudioEncoder.isConfigSupported(config)).supported; } catch (e) { /* plain samples then */ }
    this.on = true; this.show();
    this.ctx = new AudioContext({ sampleRate: opus ? 48000 : 24000 });
    await this.ctx.audioWorklet.addModule('/static/mic-worklet.js?v=7');
    const node = new AudioWorkletNode(this.ctx, 'pd-mic', { numberOfOutputs: 0, processorOptions: { size: opus ? 960 : 480 } });
    this.ctx.createMediaStreamSource(this.stream).connect(node);
    const out = (data) => { if (this.sock && this.sock.readyState === 1 && this.sock.bufferedAmount < 32000) this.sock.send(data); };
    if (opus) {
      this.enc = new AudioEncoder({ output: (c) => { const b = new Uint8Array(c.byteLength); c.copyTo(b); out(b); }, error: () => this.stop() });
      this.enc.configure(config);
    }
    let t = 0;
    node.port.onmessage = (e) => {
      const f = e.data;
      if (this.enc) {
        if (this.enc.state !== 'configured') return;
        const d = new AudioData({ format: 'f32-planar', sampleRate: 48000, numberOfFrames: f.length, numberOfChannels: 1, timestamp: t, data: f });
        t += 20000;
        this.enc.encode(d); d.close();
      } else {
        const s = new Int16Array(f.length);
        for (let i = 0; i < f.length; i++) s[i] = Math.max(-1, Math.min(1, f[i])) * 32767;
        out(s.buffer);
      }
    };
    this.sock = deviceSocket('mic', { codec: opus ? 'opus' : 'pcm' }, () => toast('The PC now uses this phone as its microphone'),
      (sock) => { if (this.sock === sock && this.on) { this.stop(); toast('Microphone stopped'); } });
  },

  stop() {
    this.on = false; this.show();
    const sock = this.sock; this.sock = null;
    if (sock) sock.close();
    if (this.stream) this.stream.getTracks().forEach((tr) => tr.stop());
    if (this.enc && this.enc.state !== 'closed') this.enc.close();
    if (this.ctx) this.ctx.close();
    this.stream = this.enc = this.ctx = null;
  },
};
$('#micBtn').addEventListener('click', () => Mic.toggle());

const Cam = {
  on: false, sock: null, stream: null, enc: null, facing: 'user', key: true, size: '', timer: 0, n: 0,
  view: $('#camView'),

  async toggle() { if (this.on) this.stop(); else await this.start(); },
  show() {
    $('#camBtn').textContent = this.on ? '📷 Stop the camera' : '📷 Use this phone as the PC\'s camera';
    $('#camBtn').classList.toggle('on', this.on);
    $('#camFlip').hidden = !this.on;
    this.view.hidden = !this.on;
  },

  async open() {
    if (this.stream) this.stream.getTracks().forEach((tr) => tr.stop());
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: false,
      video: { facingMode: this.facing, width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } } });
    this.view.srcObject = this.stream;
    await this.view.play();
    this.key = true;
  },

  async start() {
    if (!secureCheck()) return;
    if (typeof VideoEncoder === 'undefined') return toast('This browser cannot do that. Try Chrome.');
    try { await this.open(); } catch (e) { return toast('No camera: ' + e.message); }
    this.on = true; this.show();
    this.sock = deviceSocket('camera', {}, () => { toast('The PC now has the camera "Phone camera (PhoneDesk)"'); this.run(); },
      (sock) => { if (this.sock === sock && this.on) { this.stop(); toast('Camera stopped'); } });
  },

  run() { // about 30 pictures a second, as VP8 video
    this.enc = new VideoEncoder({
      output: (c) => {
        const b = new Uint8Array(c.byteLength); c.copyTo(b);
        if (this.sock && this.sock.readyState === 1 && this.sock.bufferedAmount < 600000) this.sock.send(b);
        else this.key = true; // a lost picture: start over with a whole one
      },
      error: (e) => { console.warn(e); this.size = ''; },
    });
    clearInterval(this.timer);
    this.timer = setInterval(() => this.frame(), 33);
  },

  frame() {
    const v = this.view, w = v.videoWidth & ~1, h = v.videoHeight & ~1;
    if (!this.enc || !w || !h || this.enc.encodeQueueSize > 1) return;
    if (this.size !== `${w}x${h}` || this.enc.state !== 'configured') { // started, turned or switched camera
      if (this.enc.state === 'closed') return this.run();
      this.enc.configure({ codec: 'vp8', width: w, height: h, bitrate: 1_500_000, framerate: 30, latencyMode: 'realtime' });
      this.size = `${w}x${h}`; this.key = true;
    }
    const f = new VideoFrame(v, { timestamp: performance.now() * 1000 });
    this.enc.encode(f, { keyFrame: this.key || ++this.n % 150 === 0 });
    this.key = false;
    f.close();
  },

  async flip() {
    this.facing = this.facing === 'user' ? 'environment' : 'user';
    try { await this.open(); } catch (e) { toast('No other camera'); }
  },

  stop() {
    this.on = false; this.show();
    clearInterval(this.timer);
    const sock = this.sock; this.sock = null;
    if (sock) sock.close();
    if (this.stream) this.stream.getTracks().forEach((tr) => tr.stop());
    if (this.enc && this.enc.state !== 'closed') this.enc.close();
    this.view.srcObject = null;
    this.stream = this.enc = null; this.size = '';
  },
};
$('#camBtn').addEventListener('click', () => Cam.toggle());
$('#camFlip').addEventListener('click', () => Cam.flip());
document.querySelectorAll('#sheetTools button').forEach(noFocusSteal);

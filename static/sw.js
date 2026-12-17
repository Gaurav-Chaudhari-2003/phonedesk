'use strict';
/* Only for "Share → PhoneDesk": keeps what another app shared until the page sends it to the PC with
   its key. Everything else goes to the network as usual: nothing is cached here. */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method === 'POST' && url.pathname === '/share') e.respondWith(keep(e.request));
});

async function keep(request) {
  try {
    const form = await request.formData(), cache = await caches.open('pd-share');
    for (const key of await cache.keys()) await cache.delete(key);
    const files = form.getAll('file').filter((f) => typeof f === 'object');
    await Promise.all(files.map((f, i) => cache.put(`/shared/${i}`, new Response(f, {
      headers: { 'Content-Type': f.type || 'application/octet-stream', 'X-Name': encodeURIComponent(f.name || `file-${i + 1}`) },
    }))));
    const text = ['title', 'text', 'url'].map((k) => form.get(k)).filter((v) => typeof v === 'string' && v).join('\n');
    await cache.put('/shared/info', new Response(JSON.stringify({ files: files.length, text })));
    return Response.redirect('/?share=1', 303);
  } catch (err) {
    return Response.redirect('/?share=0', 303);
  }
}

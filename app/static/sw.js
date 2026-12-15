// Minimal service worker: makes BrickCellar installable and caches static assets (network first, cache as offline fallback).
// Pages and API calls always go to the network (they are authenticated and change often).
const CACHE = 'brickcellar-static-v2';
self.addEventListener('install', e => { self.skipWaiting(); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || !u.pathname.startsWith('/static/')) return;
  e.respondWith(caches.open(CACHE).then(async c => {
    // network first (so updates show up at once), cache only as an offline fallback
    try { const r = await fetch(e.request); if (r.ok) c.put(e.request, r.clone()); return r; }
    catch (err) { return (await c.match(e.request)) || Response.error(); }
  }));
});

// Solo atiende la navegación: siempre red primero y, sin servidor, la página offline.
// Todo lo demás (/api, SSE, descargas, recursos y otros orígenes) va directo a la red,
// salvo el script de la página offline.
const CACHE = 'musica-offline';
const OFFLINE = '/offline.html';
// La página offline carga su script (CSP: solo 'self'); se guarda y se sirve con ella.
const OFFLINE_SCRIPT = '/offline.js';

async function saveOfflinePage() {
  const cache = await caches.open(CACHE);
  await Promise.all(
    [OFFLINE, OFFLINE_SCRIPT].map((path) => cache.add(new Request(path, { cache: 'no-cache' }))),
  );
}

self.addEventListener('install', (event) => {
  self.skipWaiting(); // nunca se queda esperando; no recarga las páginas abiertas
  event.waitUntil(saveOfflinePage());
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const old = (await caches.keys()).filter((n) => n.startsWith('musica-') && n !== CACHE);
      await Promise.all(old.map((name) => caches.delete(name)));
      await self.clients.claim();
    })(),
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (url.origin === self.location.origin && url.pathname === OFFLINE_SCRIPT) {
    // Red primero (siempre al día) y, sin servidor, la copia guardada.
    event.respondWith(fetch(request).catch(() => caches.match(OFFLINE_SCRIPT, { cacheName: CACHE })));
    return;
  }
  if (request.mode !== 'navigate' || url.origin !== self.location.origin) return;
  if (url.pathname === '/api' || url.pathname.startsWith('/api/')) return;

  const response = fetch(request, { cache: 'no-cache' });
  event.respondWith(response.catch(() => caches.match(OFFLINE, { cacheName: CACHE })));
  // La copia offline se renueva con cada visita: un build nuevo puede haberla cambiado.
  event.waitUntil(response.then(saveOfflinePage).catch(() => {}));
});

// ASaver (iPhone): la web se abre al instante desde la caché y se actualiza en segundo plano.
const CACHE = 'asaver-ios-v2';
const BASICOS = ['./', 'manifest.webmanifest', 'icons/icon-192.png', 'icons/icon-512.png', 'icons/icon.svg', 'icons/apple-touch-icon.png'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(BASICOS)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  // Solo la propia web; nunca los scripts de ios/ (deben llegar siempre actualizados).
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname.includes('/ios/')) return;
  const clave = e.request.mode === 'navigate' ? './' : e.request;
  // «Stale-while-revalidate»: responde con la copia guardada y la renueva por detrás.
  // Los cambios publicados se ven en la siguiente apertura; sin conexión sigue funcionando.
  e.respondWith(caches.open(CACHE).then(async (c) => {
    const guardada = await c.match(clave);
    const red = fetch(e.request)
      .then((r) => { if (r.ok) c.put(clave, r.clone()); return r; })
      .catch(() => guardada);
    if (guardada) { e.waitUntil(red.then(() => {}, () => {})); return guardada; }
    return red;
  }));
});

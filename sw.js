// ASaver (iPhone): permite añadir la web a la pantalla de inicio y abrirla sin conexión.
const CACHE = 'asaver-ios-v1';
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
  e.respondWith(
    fetch(e.request)
      .then((r) => { const copia = r.clone(); caches.open(CACHE).then((c) => c.put(clave, copia)); return r; })
      .catch(() => caches.match(clave))
  );
});

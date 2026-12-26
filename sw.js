// ASaver (iPhone): la web se abre al instante desde la caché y se renueva por detrás.
const CACHE = 'asaver-ios-v3';
const BASICOS = ['./', 'manifest.webmanifest', 'icons/icon-192.png', 'icons/icon-512.png', 'icons/icon.svg', 'icons/apple-touch-icon.png'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE)
    .then((c) => c.addAll(BASICOS.map((u) => new Request(u, { cache: 'reload' }))))
    .then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil((async () => {
    // Todas las webs de usuario.github.io comparten almacén: solo se borran las cachés de ASaver.
    const viejas = (await caches.keys()).filter((k) => k.startsWith('asaver-ios-') && k !== CACHE);
    await Promise.all(viejas.map((k) => caches.delete(k)));
    await self.clients.claim();
    if (viejas.length) recargar();  // sin esperarla: la recarga necesita que esta activación termine
  })());
});

// Venía de una versión anterior: recarga la web abierta para que la nueva se vea ya.
async function recargar() {
  for (const c of await self.clients.matchAll({ type: 'window' })) {
    try { c.navigate(c.url).catch(() => {}); } catch { /* sin navigate(): se verá al volver a abrirla */ }
  }
}

// Trae la versión publicada y la guarda. Si la portada ha cambiado, avisa a la web abierta.
async function renovar(cache, clave, peticion, anterior) {
  const r = await fetch(peticion);
  if (!r.ok) return r;
  const texto = anterior && await r.clone().text();
  await cache.put(clave, r.clone());
  if (anterior && texto !== await anterior.text()) {
    await new Promise((seguir) => setTimeout(seguir, 600));  // la web tarda un instante en poder escuchar
    for (const c of await self.clients.matchAll({ type: 'window' })) c.postMessage('nueva-version');
  }
  return r;
}

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  // Solo la propia web; nunca los scripts de ios/ (deben llegar siempre actualizados).
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname.includes('/ios/')) return;
  const portada = e.request.mode === 'navigate';
  const clave = portada ? './' : e.request;
  // Responde con la copia guardada y la renueva por detrás; sin conexión sigue funcionando.
  e.respondWith((async () => {
    const cache = await caches.open(CACHE);
    const guardada = await cache.match(clave);
    const red = renovar(cache, clave, portada ? new Request('./', { cache: 'no-cache' }) : e.request,
      portada && guardada ? guardada.clone() : null);
    if (!guardada) return red;
    e.waitUntil(red.catch(() => {}));
    return guardada;
  })());
});

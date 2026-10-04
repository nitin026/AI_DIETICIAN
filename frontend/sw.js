/*
 * Service worker: makes the app installable and lets the shell (HTML, CSS,
 * JavaScript, fonts) load on a poor connection.
 *
 * Only static files are cached. API responses -- profiles, plans, chat,
 * logs -- are never cached: they are personal health data, and a stale
 * plan or target is worse than an error.
 */
const CACHE = 'ai-dietitian-shell-v1';
const SHELL = ['/', '/index.html', '/assets/css/custom_theme.css', '/manifest.webmanifest', '/assets/icons/icon.svg'];
const STATIC_DESTINATIONS = new Set(['document', 'script', 'style', 'font', 'image', 'manifest']);

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  const sameOrigin = url.origin === self.location.origin;
  const isStatic = STATIC_DESTINATIONS.has(request.destination)
    && (sameOrigin || url.hostname.endsWith('gstatic.com') || url.hostname.endsWith('googleapis.com'));
  if (!isStatic) return; // network only: API calls and anything personal

  // Stale-while-revalidate: show the cached shell at once, refresh it behind.
  event.respondWith(
    caches.open(CACHE).then(async (cache) => {
      const cached = await cache.match(request);
      const network = fetch(request)
        .then((response) => {
          if (response.ok) cache.put(request, response.clone());
          return response;
        })
        .catch(() => cached);
      return cached || network;
    }),
  );
});

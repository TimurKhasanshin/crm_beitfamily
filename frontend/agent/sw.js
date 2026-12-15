/* Beit CRM — service worker (минимальный, для установки PWA).
   Важное: НИЧЕГО не кэшируем из API — только статические файлы приложения
   в области /app/agent/, и то по принципу "сеть сначала" (чтобы всегда
   подтягивалась свежая версия, а кэш — только запасной вариант оффлайн). */
const CACHE = 'beit-agent-shell-v11';
const SCOPE_PATH = '/app/agent/';

self.addEventListener('install', (e) => { self.skipWaiting(); });

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Только GET и только статика нашего приложения. Всё остальное (API,
  // POST/PATCH/DELETE, другие домены) — напрямую в сеть, без вмешательства.
  const isAppStatic =
    req.method === 'GET' &&
    url.origin === self.location.origin &&
    url.pathname.startsWith(SCOPE_PATH);

  if (!isAppStatic) return; // пусть браузер обрабатывает сам

  // Сеть сначала, кэш — запасной вариант (оффлайн/сбой сети)
  event.respondWith(
    fetch(req)
      .then((resp) => {
        if (resp && resp.status === 200 && resp.type === 'basic') {
          const copy = resp.clone();
          caches.open(CACHE).then((c) => c.put(req, copy));
        }
        return resp;
      })
      .catch(() => caches.match(req).then((c) => c || caches.match(SCOPE_PATH)))
  );
});

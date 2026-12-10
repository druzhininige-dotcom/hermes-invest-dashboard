// INV-050 ШАГ 4.1: service worker PWA.
// Кэшируем только каркас приложения (HTML, иконки, манифест).
// Данные (/api/*) и любые чужие домены — ВСЕГДА из сети: цены и сигналы
// не должны показываться из кэша, иначе пользователь увидит вчерашний рынок.
const КЭШ = 'hermes-invest-pwa-v1';
const КАРКАС = ['./mini_app.html', './manifest.json', './icon-192.png', './icon-512.png'];

self.addEventListener('install', (е) => {
  е.waitUntil(
    caches.open(КЭШ)
      .then((к) => к.addAll(КАРКАС))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (е) => {
  е.waitUntil(
    caches.keys()
      .then((ключи) => Promise.all(
        ключи.filter((к) => к !== КЭШ).map((к) => caches.delete(к))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (е) => {
  const запрос = е.request;
  if (запрос.method !== 'GET') return;

  const адрес = new URL(запрос.url);
  const свой = адрес.origin === self.location.origin;

  // Данные и внешние API — только сеть, без кэша.
  if (!свой || адрес.pathname.startsWith('/api/')) return;

  // Переход по адресу: сеть, при обрыве — каркас из кэша.
  if (запрос.mode === 'navigate') {
    е.respondWith(
      fetch(запрос).catch(() => caches.match('./mini_app.html'))
    );
    return;
  }

  // Статика: сначала кэш, потом сеть (и запоминаем).
  е.respondWith(
    caches.match(запрос).then((изКэша) => {
      if (изКэша) return изКэша;
      return fetch(запрос).then((ответ) => {
        if (ответ && ответ.status === 200) {
          const копия = ответ.clone();
          caches.open(КЭШ).then((к) => к.put(запрос, копия));
        }
        return ответ;
      });
    })
  );
});

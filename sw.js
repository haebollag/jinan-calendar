/* 진안 달력 서비스워커 — 네트워크 우선(network-first), 오프라인일 때만 캐시 사용.
 * 같은 출처(same-origin) GET만 다룬다. 외부 링크는 건드리지 않는다.
 * data/events.json · data/sources.json 은 HTTP 캐시를 건너뛰고(no-store) 매번 새로 받는다.
 */
const CACHE = 'jinan-calendar-v4';
const SHELL = [
  '/', '/index.html', '/manifest.json',
  '/icon-192.png', '/icon-512.png', '/icon-maskable-512.png',
  '/apple-touch-icon.png', '/favicon-32.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((c) => c.addAll(SHELL)).catch(() => {}).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  let url;
  try { url = new URL(req.url); } catch (e) { return; }
  if (req.method !== 'GET') return;
  if (url.origin !== self.location.origin) return;

  const isData = url.pathname.startsWith('/data/');

  event.respondWith(
    fetch(isData ? new Request(req.url, { cache: 'no-store' }) : req)
      .then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
        }
        return res;
      })
      .catch(() =>
        caches.match(req).then((hit) =>
          hit || (req.mode === 'navigate' ? caches.match('/index.html') : undefined)
        )
      )
  );
});

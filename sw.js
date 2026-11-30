/* ===========================================================
   sw.js — 앱 셸은 캐시, Firebase RTDB 는 캐시하지 않는다
   · 페이지 이동: 네트워크 우선, 실패하면 캐시된 셸
   · 오프라인에서도 어제 회의록 화면이 그대로 열린다
   =========================================================== */

const VERSION = 'v1.0.0';
const SHELL_CACHE = `mn-shell-${VERSION}`;

const SHELL = [
  './',
  './index.html',
  './css/styles.css',
  './js/app.js',
  './js/crypto.js',
  './js/store.js',
  './js/sync.js',
  './manifest.webmanifest',
  './assets/icon-192.png?v=1',
  './assets/icon-512.png?v=1',
  './assets/icon-180.png?v=1',
  './assets/favicon.png?v=1',
];

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(SHELL_CACHE);
    await Promise.all(SHELL.map(async (url) => {
      try {
        const res = await fetch(new Request(url, { cache: 'reload' }));
        if (res.ok) await cache.put(url, res);
      } catch { /* 설치 시 오프라인이면 건너뛴다 */ }
    }));
    self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys
      .filter((k) => k.startsWith('mn-shell-') && k !== SHELL_CACHE)
      .map((k) => caches.delete(k)));
    await self.clients.claim();
  })());
});

const isCloud = (url) => /(^|\.)firebaseio\.com$/i.test(url.hostname)
  || /(^|\.)firebasedatabase\.app$/i.test(url.hostname);

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (isCloud(url)) return; // 동기화 요청은 항상 네트워크로
  if (url.origin !== self.location.origin) return;

  if (req.mode === 'navigate') {
    event.respondWith((async () => {
      try {
        const fresh = await fetch(req);
        const cache = await caches.open(SHELL_CACHE);
        cache.put('./index.html', fresh.clone()).catch(() => {});
        return fresh;
      } catch {
        const cache = await caches.open(SHELL_CACHE);
        return (await cache.match('./index.html')) || (await cache.match('./')) || Response.error();
      }
    })());
    return;
  }

  event.respondWith((async () => {
    const cache = await caches.open(SHELL_CACHE);
    const hit = await cache.match(req);
    const network = fetch(req).then((res) => {
      if (res.ok) cache.put(req, res.clone()).catch(() => {});
      return res;
    }).catch(() => null);
    if (hit) { network; return hit; }
    const res = await network;
    return res || Response.error();
  })());
});

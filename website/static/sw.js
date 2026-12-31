/* QuizForge Service Worker — installable PWA + offline shell.
 * Network-first for HTML/static assets so updates arrive immediately;
 * cached shell and static assets are used when offline. API GETs are
 * network-first with no offline cache; API mutations always hit the network.
 */
const CACHE_NAME = 'quizforge-pwa-v3.2.0-p2';
const SHELL_ASSETS = [
  '/',
  '/static/manifest.json',
  '/static/favicon.svg',
  '/static/css/app.css',
  '/static/js/app.js',
  '/static/js/core/tools.js',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
  '/static/icons/icon-maskable-512.png',
  '/static/icons/apple-touch-icon.png',
];

const OFFLINE_HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#0A0A0B">
<title>QuizForge — Offline</title>
<style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0A0A0B;color:#F5F4EF;font-family:system-ui,-apple-system,Segoe UI,sans-serif;padding:24px}
.card{max-width:420px;border:1px solid rgba(198,255,61,.25);border-radius:20px;padding:28px;background:#111113}
.mark{width:44px;height:44px;border-radius:12px;background:#C6FF3D;color:#0A0A0B;display:grid;place-items:center;font-weight:800;font-size:22px;margin-bottom:18px}
h1{font-size:24px;letter-spacing:-.03em;margin:0 0 10px}
p{color:#a9a393;line-height:1.6;font-size:14px;margin:0 0 18px}
button{background:#C6FF3D;color:#0A0A0B;border:0;border-radius:12px;padding:12px 18px;font-weight:700;font-size:14px;cursor:pointer}
</style></head><body><main class="card">
<div class="mark">Q</div>
<h1>You're offline</h1>
<p>QuizForge needs a connection for this page. Pages you've already opened and the app shell still work offline, and queued quiz attempts sync when you reconnect.</p>
<button onclick="location.reload()">Try again</button>
</main></body></html>`;

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => Promise.allSettled(SHELL_ASSETS.map((url) => cache.add(url))))
      .catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys.filter((k) => k !== CACHE_NAME && (k.startsWith('qf-') || k.startsWith('quizforge-')))
          .map((k) => caches.delete(k))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener('message', (event) => {
  if (event.data === 'SKIP_WAITING') self.skipWaiting();
});

async function networkFirst(req, fallback) {
  const cache = await caches.open(CACHE_NAME);
  try {
    const res = await fetch(req);
    if (res && res.ok) {
      const copy = res.clone();
      cache.put(req, copy).catch(() => {});
    }
    return res;
  } catch (err) {
    const cached = await cache.match(req, { ignoreSearch: true });
    if (cached) return cached;
    if (fallback) return fallback();
    throw err;
  }
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // API: always network-first; never serve stale API data offline.
  if (url.pathname.startsWith('/api/')) {
    event.respondWith(
      fetch(req).catch(() => new Response(JSON.stringify({detail: 'You are offline. Reconnect and try again.'}), {
        status: 503,
        headers: {'Content-Type': 'application/json'},
      }))
    );
    return;
  }

  // Static assets: network-first so new builds arrive immediately.
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(networkFirst(req));
    return;
  }

  // Navigations / HTML: network-first with cached shell + branded offline page.
  if (req.mode === 'navigate' || (req.headers.get('accept') || '').includes('text/html')) {
    event.respondWith(networkFirst(req, async () => {
      const cache = await caches.open(CACHE_NAME);
      const shell = await cache.match('/', { ignoreSearch: true });
      if (shell) return shell;
      return new Response(OFFLINE_HTML, {
        status: 503,
        headers: {'Content-Type': 'text/html; charset=utf-8'},
      });
    }));
    return;
  }
});

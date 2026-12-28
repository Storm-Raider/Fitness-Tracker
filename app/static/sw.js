const CACHE_VERSION = 'v0.8.0';   // 2026-12-26: rest alerts (push)
const CACHE_NAME = `fittrack-${CACHE_VERSION}`;
// Copies of pages you have opened, so they still open with no signal. Kept
// across worker versions; cleared whenever the login page is shown, so the
// next person to sign in on this device never sees the previous one's pages.
const PAGES_CACHE = 'zenkai-pages-v1';
// Exercise pictures and How-to steps, saved ahead of time while there is signal
// (the page asks once a day; see base.html) and served from here first, so the
// picker and the How-to sheet work on a gym's weak signal. Not personal data,
// so it survives sign-out, and it is kept across worker versions. Bump the
// suffix if the exercise images are ever rebuilt under the same names.
const MEDIA_CACHE = 'zenkai-exercise-media-v1';
const MEDIA_MAX = 1500;           // entries; about 25 MB at the most
const HOWTO_RE = /^\/api\/exercises\/\d+\/howto$/;

// What a session needs besides its page: the exercise list and the routines.
// Network first, the last copy when there is no signal, so a session reopened
// offline can still log. Personal, so kept with the pages (cleared at sign-out).
const SESSION_DATA = ['/api/exercises', '/routines'];

const PRECACHE = [
  '/static/manifest.json',
  '/static/icon-192.png',
  '/static/icon-512.png',
];

// Paths that mean "signed out or signing in": never cached, and showing one
// clears the saved pages.
const SIGNED_OUT = ['/login', '/logout', '/forgot-password', '/reset-password/', '/invite/accept/',
  '/delete-account'];

const OFFLINE_HTML = `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#eef1ec"><meta name="color-scheme" content="light">
<title>Offline — Zenkai</title>
<style>
  /* Drafting style (DESIGN.md), as templates/errors/error.html. No webfont link:
     the server is unreachable, so the font is whatever is already loaded. */
  :root { color-scheme: light; }
  body { margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
         background-color: #eef1ec; color: #23262b; padding: 16px;
         background-image: linear-gradient(#dde4db 1px, transparent 1px), linear-gradient(90deg, #dde4db 1px, transparent 1px);
         background-size: 13px 13px;
         font-family: 'Instrument Sans', system-ui, sans-serif; font-size: 15px; line-height: 1.5; }
  main { width: 100%; max-width: 22rem; text-align: center; }
  h1 { font-weight: 700; font-size: 30px; letter-spacing: -0.01em; line-height: 1.15; margin: 0 0 8px; }
  p { color: #5b615b; margin: 0 0 40px; }
  button { min-height: 56px; width: 100%; border: 0; border-radius: 4px; background: #23262b;
           color: #eef1ec; font: inherit; font-weight: 700; cursor: pointer; }
  button:hover { background: #3a3e44; }
  button:focus-visible { outline: 2px solid #23262b; outline-offset: 2px; }
</style></head>
<body><main>
  <h1>You're offline</h1>
  <p>Zenkai can't reach the server. Pages you have opened before still work offline; this one hasn't been opened on this device yet.</p>
  <button onclick="location.reload()">Try again</button>
</main></body></html>`;

function offlineResponse() {
  return new Response(OFFLINE_HTML, {
    status: 503,
    headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' },
  });
}

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(PRECACHE))
  );
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const old = (await caches.keys()).filter(k => k !== CACHE_NAME && k !== PAGES_CACHE && k !== MEDIA_CACHE);
    await Promise.all(old.map(k => caches.delete(k)));
    await self.clients.claim();
    // Force every open window to reload once when a NEW worker version takes
    // over, so a device stuck on a stale cached page (common with installed
    // iOS PWAs) self-heals on the next launch instead of needing a manual
    // cache clear. Fires once per version bump (an old version's cache is
    // there to replace) — no reload loop. Not on a first install: that
    // reloaded the login page a moment after it opened, cancelling a sign-in
    // already sent.
    if (!old.length) return;
    const clients = await self.clients.matchAll({ type: 'window' });
    clients.forEach(c => { try { c.navigate(c.url); } catch (e) {} });
  })());
});

async function navigate(request, url) {
  if (SIGNED_OUT.some(p => url.pathname === p || (p.endsWith('/') && url.pathname.startsWith(p)))) {
    await caches.delete(PAGES_CACHE);
    return fetch(request).catch(offlineResponse);
  }
  try {
    const response = await fetch(request);
    const type = response.headers.get('Content-Type') || '';
    // Only a real page: not an error, not a redirect to the login page.
    if (response.ok && !response.redirected && type.startsWith('text/html')) {
      const copy = response.clone();
      caches.open(PAGES_CACHE).then(cache => cache.put(request, copy));
    }
    return response;
  } catch (e) {
    const cached = await caches.match(request, { cacheName: PAGES_CACHE });
    if (cached) return cached;
    // A session started from a routine was opened as /workouts/12?routine=3 and
    // is reopened as /workouts/12: the same page.
    const same = /^\/workouts\/\d+$/.test(url.pathname)
      && await caches.match(request, { cacheName: PAGES_CACHE, ignoreSearch: true });
    return same || offlineResponse();
  }
}

async function sessionData(request) {
  try {
    const response = await fetch(request);
    if (keepable(response, 'application/json')) {
      const copy = response.clone();
      caches.open(PAGES_CACHE).then(cache => cache.put(request, copy));
    }
    return response;
  } catch (e) {
    const saved = await caches.match(request, { cacheName: PAGES_CACHE });
    if (saved) return saved;
    throw e;
  }
}

// A usable response to keep: a real answer, not a redirect to the login page.
function keepable(response, type) {
  return response.ok && !response.redirected
    && (response.headers.get('Content-Type') || '').startsWith(type);
}

// Pictures: from the phone if saved, else the network (and save it).
async function exerciseImage(request) {
  const cache = await caches.open(MEDIA_CACHE);
  const saved = await cache.match(request);
  if (saved) return saved;
  const response = await fetch(request);
  if (keepable(response, 'image/')) cache.put(request, response.clone());
  return response;
}

// How-to steps: the saved copy at once, refreshed in the background; the
// network when nothing is saved yet.
async function exerciseHowto(event) {
  const cache = await caches.open(MEDIA_CACHE);
  const saved = await cache.match(event.request);
  const fresh = fetch(event.request).then(response => {
    if (keepable(response, 'application/json')) cache.put(event.request, response.clone());
    return response;
  });
  if (saved) {
    event.waitUntil(fresh.catch(() => {}));
    return saved;
  }
  return fresh;
}

// "Save these for offline": fetch what isn't saved yet, a few at a time, then
// trim anything beyond MEDIA_MAX that isn't on the list. Replies with a count.
async function warmMedia(urls) {
  const cache = await caches.open(MEDIA_CACHE);
  const wanted = new Set(urls.map(u => new URL(u, self.location.origin).href));
  const have = new Set((await cache.keys()).map(r => r.url));
  const todo = [...wanted].filter(u => !have.has(u));
  let saved = 0, failed = 0;
  async function worker() {
    while (todo.length) {
      const url = todo.shift();
      try {
        const response = await fetch(url, { credentials: 'same-origin' });
        const type = HOWTO_RE.test(new URL(url).pathname) ? 'application/json' : 'image/';
        if (keepable(response, type)) { await cache.put(url, response); saved++; }
        else failed++;
      } catch (e) {
        failed++;
        if (!self.navigator.onLine) break;     // signal gone: stop, try again next time
      }
    }
  }
  await Promise.all([worker(), worker(), worker(), worker()]);
  const keys = await cache.keys();
  if (keys.length > MEDIA_MAX) {
    const extra = keys.filter(r => !wanted.has(r.url)).slice(0, keys.length - MEDIA_MAX);
    await Promise.all(extra.map(r => cache.delete(r)));
  }
  return { saved, failed, total: wanted.size, already: wanted.size - saved - failed };
}

self.addEventListener('message', event => {
  const data = event.data || {};
  if (data.type !== 'warm-exercise-media' || !Array.isArray(data.urls)) return;
  const urls = data.urls.filter(u => typeof u === 'string'
    && (u.startsWith('/static/exercises/') || HOWTO_RE.test(u)));
  event.waitUntil(warmMedia(urls).then(result => {
    if (event.source) event.source.postMessage({ type: 'warm-exercise-media-done', ...result });
  }));
});

// Rest alerts (app/routes/rest_alert.py). Every push must show a notification:
// iOS withdraws the permission from an app that receives one silently.
self.addEventListener('push', event => {
  let data = {};
  try { data = event.data.json(); } catch (e) {}
  event.waitUntil(self.registration.showNotification(data.title || 'Rest over', {
    body: data.body || '',
    tag: 'rest',                         // a new alert replaces the last one
    icon: '/static/icon-192.png',
    data: { path: data.path || '/' },
  }));
});

// Tapped: back to the session. A window already on it is only brought forward,
// so numbers typed for the next set stay.
self.addEventListener('notificationclick', event => {
  event.notification.close();
  const path = (event.notification.data || {}).path || '/';
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    const there = windows.find(c => new URL(c.url).pathname === path);
    if (there) return there.focus();
    if (windows.length) {
      try {
        await windows[0].focus();
        return await windows[0].navigate(path);
      } catch (e) {}
    }
    return self.clients.openWindow(path);
  })());
});

self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET') return;

  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname.startsWith('/static/exercises/')) {
    event.respondWith(exerciseImage(event.request));
  } else if (HOWTO_RE.test(url.pathname)) {
    event.respondWith(exerciseHowto(event));
  } else if (url.pathname.startsWith('/static/')) {
    // Cache-first for static assets
    event.respondWith(
      caches.match(event.request).then(cached => {
        if (cached) return cached;
        return fetch(event.request).then(response => {
          const clone = response.clone();
          caches.open(CACHE_NAME).then(cache => cache.put(event.request, clone));
          return response;
        });
      })
    );
  } else if (SESSION_DATA.includes(url.pathname) && event.request.mode !== 'navigate') {
    event.respondWith(sessionData(event.request));
  } else if (event.request.mode === 'navigate') {
    // Network-first for pages; the saved copy (or an offline page) when the Pi
    // is unreachable.
    event.respondWith(navigate(event.request, url));
  }
  // Everything else (fetch/HTMX/API calls, event streams) goes straight to the
  // network, so the page's own code sees the failure and can say so.
});

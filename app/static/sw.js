// Installable-app service worker. Pages are always fetched from the network
// (spending data must be fresh): at most a few seconds early, when the link was
// touched. When that fails, a small offline notice replaces the browser's error page.
const OFFLINE_HTML = `<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Нет сети</title>
<body style="font:16px/1.5 -apple-system,system-ui,sans-serif;display:grid;place-items:center;min-height:90vh;margin:0 16px;text-align:center;background:#eef0ec;color:#17201b">
<div><div style="font-size:40px">📡</div><b>Нет связи с сервером</b><br>
<span style="color:#6b746e">Проверь интернет и обнови страницу.</span></div></body></html>`;

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));

// Pages the app started loading on a touch of their link (X-Prefetch), kept
// for a few seconds for the navigation that follows. Taken once; any write
// drops them all, so a page is never older than the last save.
const PREFETCH_TTL_MS = 10000;
const prefetched = new Map(); // url -> { at, response: Promise<Response|null> }

function takePrefetched(url) {
  const entry = prefetched.get(url);
  prefetched.delete(url);
  if (!entry || Date.now() - entry.at > PREFETCH_TTL_MS) return null;
  return entry.response;
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') {
    // A page's timing report (base.html) writes nothing.
    if (new URL(request.url).pathname !== '/perf') prefetched.clear();
    return;
  }
  if (request.headers.get('X-Prefetch')) {
    const response = fetch(request).then(
      // Only a page as it is: a redirect (e.g. to the sign-in page) cannot
      // answer a navigation, and an error is better fetched again.
      (res) => (res.ok && !res.redirected ? res : null),
      () => null
    );
    prefetched.set(request.url, { at: Date.now(), response });
    // The page that asked does not read it: the body is kept for the navigation.
    event.respondWith(response.then(() => new Response(null, { status: 204 })));
    return;
  }
  if (request.mode !== 'navigate') return;
  const early = takePrefetched(request.url.split('#')[0]);
  event.respondWith(
    (early || Promise.resolve(null))
      .then((res) => res || fetch(request))
      .catch(
        () => new Response(OFFLINE_HTML, { headers: { 'Content-Type': 'text/html; charset=utf-8' } })
      )
  );
});

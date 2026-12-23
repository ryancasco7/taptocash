/* TapCash Service Worker
 * Security rule: NEVER cache authenticated wallet, transaction, payout, or admin responses.
 */
const CACHE_NAME = "tapcash-shell-v1";
const STATIC_ASSETS = [
  "/offline",
  "/static/css/custom.css",
  "/static/js/app.js",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS)).catch(() => null)
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Never intercept non-GET or sensitive authenticated routes
  if (
    req.method !== "GET" ||
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/admin") ||
    url.pathname.startsWith("/wallet") ||
    url.pathname.startsWith("/withdraw") ||
    url.pathname.startsWith("/transactions") ||
    url.pathname.startsWith("/auth")
  ) {
    return;
  }

  // Cache-first only for immutable static assets
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(req).then((cached) => cached || fetch(req))
    );
    return;
  }

  // Network-first with offline fallback for navigation
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(() => caches.match("/offline"))
    );
  }
});

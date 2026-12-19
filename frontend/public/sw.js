/* RcadeStation service worker: kept small on purpose.
 * It lets phones install the site as an app, and shows a friendly page when
 * the server can't be reached. It caches nothing else: games, saves, the API
 * and live play always go straight to the server, and a new release is
 * picked up on the next page load like before. */
const CACHE = "rcade-shell-1";
const OFFLINE = "/offline.html";

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll([OFFLINE, "/icon-192.png"])).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;        // everything but page loads: untouched
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});

// The board's service worker. Its only job: when a page load cannot reach the board's server, it answers with
// offline.html instead of the browser's error page. It keeps offline.html and nothing else. It never keeps or reads
// the board page, which carries the token, and it lets every other request through untouched.
const CACHE = "river-board-offline";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.add("/offline.html")).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  if (event.request.mode !== "navigate") return;
  event.respondWith(fetch(event.request).then((response) => {
    // The server answered, so take its current offline.html: a newer plugin's page replaces the kept one.
    event.waitUntil(caches.open(CACHE).then((cache) => cache.add("/offline.html")).catch(() => {}));
    return response;
  }, () => caches.match("/offline.html")));
});

// Offline shell only: CSS, JS and icons. Pages with shop or customer data are NEVER cached.
var CACHE = "bizsaathi-shell-v1";
var SHELL = ["/static/web/app.css", "/static/web/app.js", "/static/web/icon-192.png", "/static/web/offline.html"];
self.addEventListener("install", function (e) { e.waitUntil(caches.open(CACHE).then(function (c) { return c.addAll(SHELL); })); });
self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }));
});
self.addEventListener("fetch", function (e) {
  var url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) { return; }
  if (url.pathname.indexOf("/static/web/") === 0) {
    e.respondWith(caches.match(e.request).then(function (r) { return r || fetch(e.request); }));
  } else if (e.request.mode === "navigate") {
    e.respondWith(fetch(e.request).catch(function () { return caches.match("/static/web/offline.html"); }));
  }
});

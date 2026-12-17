// Offline shell only: CSS, JS and icons. Pages with shop or customer data are NEVER cached.
// Also: files shared in from other apps (held for a moment, deleted as soon as the page reads them) and alerts.
var V = "__ASSET_V__";  // the server puts the files' version here (app/web/assets.py)
var CACHE = "bizsaathi-shell-" + V;
var SHARE = "bizsaathi-share";
var SHELL = ["/static/web/app.css?v=" + V, "/static/web/app.js?v=" + V, "/static/web/icon-192.png", "/static/web/offline.html"];
self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(CACHE).then(function (c) { // cache: "reload" = straight from the server, never an old copy from the browser's own cache
    return c.addAll(SHELL.map(function (u) { return new Request(u, {cache: "reload"}); })); }).then(function () { return self.skipWaiting(); }));
});
self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

// Android share sheet -> POST /app/share-in (manifest share_target). Keep only the file, then show the choice page.
function receiveShare(request) {
  return request.formData().then(function (form) {
    var file = form.get("file");
    return caches.delete(SHARE).then(function () {
      if (!file || typeof file === "string") { return; }
      return caches.open(SHARE).then(function (c) {
        return c.put("/shared-file", new Response(file, { headers: {
          "Content-Type": file.type || "application/octet-stream", "X-Name": encodeURIComponent(file.name || "shared") } }));
      });
    });
  }).catch(function () {}).then(function () { return Response.redirect("/app/share-in", 303); });
}

self.addEventListener("fetch", function (e) {
  var url = new URL(e.request.url);
  if (url.origin !== location.origin) { return; }
  if (e.request.method === "POST" && url.pathname === "/app/share-in") { e.respondWith(receiveShare(e.request)); return; }
  if (e.request.method !== "GET") { return; }
  if (url.pathname.indexOf("/static/web/") === 0) {
    // Versioned links (?v=) never change, so the cached copy is right; anything else is fetched and kept.
    e.respondWith(caches.match(e.request).then(function (r) {
      return r || fetch(e.request).then(function (res) {
        if (res.ok && url.search) { var copy = res.clone(); caches.open(CACHE).then(function (c) { c.put(e.request, copy); }); }
        return res;
      }).catch(function () { return caches.match(e.request, {ignoreSearch: true}); });
    }));
  } else if (e.request.mode === "navigate") {
    e.respondWith(fetch(e.request).catch(function () { return caches.match("/static/web/offline.html"); }));
  }
});

// Owner alerts (app/bot/push.py). The text is shown as sent; tapping opens BizSaathi.
self.addEventListener("push", function (e) {
  var d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(d.title || "BizSaathi", {
    body: d.body || "", icon: "/static/web/icon-192.png", badge: "/static/web/icon-192.png",
    data: { url: d.url || "/app" }, tag: "bizsaathi-" + Date.now()
  }));
});
self.addEventListener("notificationclick", function (e) {
  e.notification.close();
  var path = (e.notification.data && e.notification.data.url) || "/app";
  if (path.indexOf("/app") !== 0) { path = "/app"; }
  var target = new URL(path, location.origin).href;
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if (list[i].url.indexOf(location.origin) === 0 && "focus" in list[i]) {
        return list[i].navigate(target).then(function (c) { return c && c.focus(); }).catch(function () { return list[i].focus(); });
      }
    }
    return self.clients.openWindow(target);
  }));
});

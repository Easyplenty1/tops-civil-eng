/* 3.0 Dec: keeps the phone app itself on the phone, so it opens with no connection. The data lives in IndexedDB;
   /api is never cached. */
var CACHE = "tops-m-v13";
var SHELL = ["./", "index.html", "m.js", "m.css", "manifest.webmanifest", "icon-192.png", "logo.png", "icon-512.png",
             "nunito-latin-400-normal.woff2", "nunito-latin-700-normal.woff2", "nunito-latin-800-normal.woff2",
             "xlsx.min.js", "jszip.min.js", "jspdf.min.js", "jspdf.autotable.min.js", "pdf.min.js", "pdf.worker.min.js"];
self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(CACHE).then(function (c) { return c.addAll(SHELL); }).then(function () { return self.skipWaiting(); }));
});
self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (ks) {
    return Promise.all(ks.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});
self.addEventListener("fetch", function (e) {
  var u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.pathname.indexOf("/api/") === 0 || u.pathname.indexOf("/m/") !== 0 && u.pathname !== "/m") return;
  e.respondWith(fetch(e.request).then(function (r) {          // newest app when the PC answers, the kept one when not
    if (r && r.ok) { var cp = r.clone(); caches.open(CACHE).then(function (c) { c.put(e.request, cp); }); }
    return r;
  }).catch(function () {
    return caches.match(e.request, { ignoreSearch: true }).then(function (m) { return m || caches.match("index.html"); });
  }));
});

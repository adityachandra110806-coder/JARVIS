// Caches only the static shell. /api/* is never cached.
const SHELL = ["index.html", "app.js", "sync.js", "manifest.webmanifest"];
self.addEventListener("install", (e) => e.waitUntil(caches.open("jarvis-shell-v2").then((c) => c.addAll(SHELL))));
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (u.pathname.startsWith("/api/")) return;
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});

/* Med Reviewer Hub — offline support.
   - data/*.js (versioned with ?v=): cache-first, so bump ?v= in index.html after editing a data file.
     If the new version can't be downloaded, the newest saved older one is used, so an exam never opens empty.
   - img/*: served from the cache instantly, refreshed in the background (stale-while-revalidate),
     so a photo you've seen once never waits on the network again.
   - everything else: network-first, falling back to the cache when offline or when the network
     takes longer than NET_WAIT (so weak Wi-Fi doesn't leave the app hanging). */
const CACHE = "medrev-shell-v1";
const IMG = "medrev-img-v1";
const NET_WAIT = 3000;   /* ms to wait for the network before showing the saved page */
const SHELL = ["./", "index.html", "manifest.webmanifest", "icons/icon-192.png", "icons/icon-512.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE && k !== IMG && k.indexOf("medrev-") === 0).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("message", e => {
  const urls = (e.data && e.data.cache) || [];
  if (urls.length) e.waitUntil(caches.open(CACHE).then(c => Promise.all(urls.map(u => c.match(u).then(h => (h && h.ok) ? h : c.add(u)).catch(() => {})))));
});
self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (/\/img\//.test(url.pathname)) {
    e.respondWith(caches.open(IMG).then(async c => {
      const hit = await c.match(req, { ignoreSearch: true });
      const net = fetch(req).then(res => { if (res.ok) c.put(req, res.clone()); return res; });
      if (hit) { e.waitUntil(net.catch(() => {})); return hit; }
      return net;
    }));
    return;
  }
  if (/\/data\/[^/]+\.js$/.test(url.pathname)) {
    const older = async () => {
      const c = await caches.open(CACHE), k = (await c.keys()).filter(k => new URL(k.url).pathname === url.pathname).pop();
      return k && c.match(k);
    };
    e.respondWith(caches.match(req).then(hit => (hit && hit.ok) ? hit : fetch(req).then(async res => {
      if (!res.ok) return (await older()) || res;   /* never keep a failed download, or drop the good copy for it */
      const copy = res.clone();
      caches.open(CACHE).then(async c => {
        await c.put(req, copy);
        for (const k of await c.keys()) { const u = new URL(k.url); if (u.pathname === url.pathname && u.search !== url.search) c.delete(k); }
      });
      return res;
    }, async err => { const old = await older(); if (old) return old; throw err; })));
    return;
  }
  /* network first, but don't hang on weak Wi-Fi: after NET_WAIT ms the saved copy is shown
     (the network answer still lands in the cache for next time) */
  const net = fetch(req).then(res => {
    if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(req, copy)); }
    return res;
  });
  const saved = () => caches.match(req).then(h => h || (req.mode === "navigate" ? caches.match("index.html") : undefined));
  e.respondWith((async () => {
    try {
      const res = await Promise.race([net, new Promise(r => setTimeout(r, NET_WAIT))]);
      if (res) return res;
    } catch (err) { /* offline or failed: use the saved copy */ }
    const hit = await saved();
    if (hit) { e.waitUntil(net.catch(() => {})); return hit; }
    return net;   /* nothing saved yet: keep waiting for the network */
  })());
});

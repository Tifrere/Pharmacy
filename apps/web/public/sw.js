/* NEURYNEX Pharmacy : service worker de la caisse hors ligne.
   Réseau d'abord pour tout (l'application reste toujours à jour quand la connexion tient),
   copie locale en secours pendant une coupure. Les appels à l'API (autre origine) ne passent
   pas par ici : la caisse gère elle-même sa file de ventes dans IndexedDB. */
const CACHE = "nx-shell-v1";
const FALLBACK = "/caisse";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((c) => c.add(new Request(FALLBACK, { cache: "reload" })).catch(() => {}))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith("nx-shell-") && k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/_next/webpack-hmr") || url.pathname.includes("hot-update")) return;

  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    try {
      const res = await fetch(req);
      if (res.ok && res.type === "basic") cache.put(req, res.clone()).catch(() => {});
      return res;
    } catch (err) {
      const hit = await cache.match(req);
      if (hit) return hit;
      if (req.mode === "navigate") {
        const page = (await cache.match(url.pathname, { ignoreSearch: true })) || (await cache.match(FALLBACK));
        if (page) return page;
        return new Response(
          '<!doctype html><meta charset="utf-8"><title>Hors ligne</title>' +
          '<body style="font-family:system-ui;background:#0b1220;color:#e2e8f0;padding:40px">' +
          "<h1>Pas de connexion</h1><p>Cette page n'est pas disponible hors ligne. " +
          '<a style="color:#22d3ee" href="/caisse">Ouvrir la caisse</a>, qui continue de vendre pendant la coupure.</p>',
          { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } },
        );
      }
      throw err;
    }
  })());
});

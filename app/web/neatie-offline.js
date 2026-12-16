const shell = 'neatie-offline-shell-v1';
const root = new URL(self.registration.scope);
const shellAssets = [
  'index.html',
  'flutter_bootstrap.js',
  'hls.light.min.js',
  'neatie-hls.js',
  'main.dart.js',
  'assets/AssetManifest.bin.json',
  'assets/FontManifest.json',
  'canvaskit/chromium/canvaskit.js',
  'canvaskit/chromium/canvaskit.wasm',
  'canvaskit/canvaskit.js',
  'canvaskit/canvaskit.wasm',
  'icons/neatie.svg',
];

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(shell);
    await cache.addAll(shellAssets.map((asset) => new URL(asset, root).href));
    const fonts = await cache.match(new URL('assets/FontManifest.json', root));
    const manifest = await fonts.json();
    const urls = manifest.flatMap((family) =>
      family.fonts.map((font) => new URL('assets/' + font.asset, root).href));
    // Some icon fonts are tree-shaken and absent in a particular build.
    await Promise.allSettled(urls.map((url) => cache.add(url)));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (url.origin !== root.origin || request.method !== 'GET' ||
      !url.pathname.startsWith(root.pathname)) return;
  const path = url.pathname.slice(root.pathname.length);
  const navigation = request.mode === 'navigate' && (path === '' || path === 'index.html');
  if (!navigation && !shellAssets.includes(path) &&
      !/^(assets|canvaskit|icons)\//.test(path)) return;

  const key = navigation ? new URL('index.html', root).href : url.origin + url.pathname;
  event.respondWith((async () => {
    const cache = await caches.open(shell);
    try {
      const response = await fetch(request);
      if (response.ok) await cache.put(key, response.clone()).catch(() => {});
      return response;
    } catch (error) {
      const copy = await cache.match(key);
      if (copy) return copy;
      throw error;
    }
  })());
});

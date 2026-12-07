// Retirement stub. The previous version registered a service worker here that
// served a cached copy of the page. Browsers re-check this file, so this
// replacement takes over, deletes those caches, unregisters itself and reloads
// open tabs onto the live page. Safe to delete from the repo after a few months.
self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names.filter((n) => n.startsWith('headline-briefing-')).map((n) => caches.delete(n)));
    await self.registration.unregister();
    const clients = await self.clients.matchAll({ type: 'window' });
    clients.forEach((client) => client.navigate(client.url));
  })());
});

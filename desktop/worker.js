// Complete the last portable save even when the originating tab has closed.
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('message', event => {
  if (typeof event.data === 'string' && event.source?.url?.startsWith(self.location.origin + '/')) {
    event.waitUntil(fetch('/_tecd/sync', {method:'POST', body:event.data}));
  }
});

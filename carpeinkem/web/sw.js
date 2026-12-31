// Runs in the background on a phone that has alerts on, and shows each one as it arrives.
self.addEventListener('push', event => {
  let alert = {};
  try { alert = event.data.json(); } catch {}
  // Something has to be shown every time, or iPhones turn alerts off.
  event.waitUntil(self.registration.showNotification(alert.title || 'Reminder', {
    body: alert.body || '', tag: alert.tag || 'reminder', icon: '/icon-192.png', badge: '/badge.png',
    data: alert.url || '/reminders',  // the page it opens
  }));
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil(clients.openWindow(event.notification.data || '/reminders'));
});

// Now and then a browser swaps its push address for a new one.
self.addEventListener('pushsubscriptionchange', event => {
  event.waitUntil((async () => {
    const key = event.oldSubscription?.options.applicationServerKey;
    const now = event.newSubscription || (key && await self.registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }));
    if (!now) return;
    const { endpoint, keys } = now.toJSON();
    await fetch('/alerts', { method: 'POST', body: new URLSearchParams({ endpoint, ...keys, moved: '1' }) });
  })());
});

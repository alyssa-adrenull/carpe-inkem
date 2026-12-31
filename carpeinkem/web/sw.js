// Runs in the background on a phone that has the app or alerts on.

// Shows each alert as it arrives.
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

// Without a connection, the app would open to a browser's error. This is all it shows instead, and nothing from
// anyone's calendar is ever saved here. A form that's being sent is left to the browser, which can send it again.
const OFFLINE = `<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>No connection · Carpe Inkem</title>
<style>
:root { color-scheme: light dark; } body { margin: 0; min-height: 100vh; display: grid; place-content: center; justify-items: center; text-align: center; font: 17px/1.45 system-ui, sans-serif; padding: 24px; box-sizing: border-box; }
h1 { font-size: 30px; margin: 0; } p { max-width: 34ch; margin: 12px 0 20px; } button { font: inherit; font-weight: 600; min-height: 44px; padding: 8px 18px; }
</style>
<h1>Carpe later</h1>
<p>Your calendar can't be reached right now. Check your connection. This page tries again every minute.</p>
<button onclick="location.reload()">Try again</button>
<script>addEventListener('online', () => location.reload()); setTimeout(() => location.reload(), 60000);</script>
</html>`;

self.addEventListener('fetch', event => {
  if (event.request.mode !== 'navigate' || event.request.method !== 'GET') return;
  event.respondWith(fetch(event.request).catch(() =>
    new Response(OFFLINE, { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } })));
});

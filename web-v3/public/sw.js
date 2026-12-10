// Herald Health service worker: shows browser push notifications for the clinician workspace.
// Push content never includes patient names or readings; the page it opens requires sign-in.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch { data = {}; }
  const title = data.title || "Herald Health";
  event.waitUntil(self.registration.showNotification(title, {
    body: data.body || "Sign in to Herald Health to review.",
    tag: data.tag || undefined,
    renotify: Boolean(data.tag),
    requireInteraction: Boolean(data.require_interaction),
    icon: "/icon.svg",
    badge: "/icon.svg",
    data: { url: data.url || "/" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL((event.notification.data && event.notification.data.url) || "/", self.location.origin);
  if (target.origin !== self.location.origin) return;
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const client of windows) {
      if (new URL(client.url).origin === target.origin && "focus" in client) {
        await client.navigate(target.href).catch(() => undefined);
        return client.focus();
      }
    }
    return self.clients.openWindow(target.href);
  })());
});

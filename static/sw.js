/* Jarvis service worker: shows Jarvis "calls" (encrypted Web Push) even when the page is closed. */
const RING = [600, 250, 600, 250, 600, 900, 600, 250, 600, 250, 600];

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (_) { data = { title: "Jarvis", body: event.data && event.data.text() }; }
  const title = data.title || "Jarvis";
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    // If Jarvis is open and visible, let the page announce it instead of a system notification.
    const visible = windows.find((client) => client.visibilityState === "visible");
    if (visible) { visible.postMessage({ type: "jarvis-call", data }); }
    await self.registration.showNotification(title, {
      body: data.body || "",
      tag: data.tag || "jarvis",
      renotify: true,
      requireInteraction: true,
      vibrate: RING,
      icon: "/static/icons/icon-192.png",
      badge: "/static/icons/badge-96.png",
      timestamp: Date.now(),
      actions: [{ action: "open", title: "Answer" }, { action: "dismiss", title: "Dismiss" }],
      data: { url: data.url || "/", speak: data.speak || `${title}. ${data.body || ""}` },
    });
  })());
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  if (event.action === "dismiss") return;
  const { url, speak } = event.notification.data || {};
  const target = `${url || "/"}#announce=${encodeURIComponent(speak || "")}`;
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const client of windows) {
      if (new URL(client.url).origin === self.location.origin) {
        client.postMessage({ type: "jarvis-announce", speak });
        return client.focus();
      }
    }
    return self.clients.openWindow(target);
  })());
});

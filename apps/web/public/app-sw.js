// SPDX-License-Identifier: Apache-2.0
// The service worker of one app (S112-30), registered with the scope `/a/{org}/{app}/`. It only notifies:
// no `fetch` listener, no cache, no request of its own. A notice carries no action and no content of what
// waits, and it opens or reuses a window of this app only.
"use strict";

self.addEventListener("push", (event) => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch {
    payload = {};
  }
  const text = (value, fallback) => (typeof value === "string" && value !== "" ? value : fallback);
  const ref = payload && typeof payload.ref === "object" && payload.ref !== null ? payload.ref : {};
  event.waitUntil(
    self.registration.showNotification(text(payload.title, ""), {
      body: text(payload.line, ""),
      // One notification per thing that waits: a second push for it replaces the first.
      tag: text(ref.kind, "app") + ":" + text(ref.id, ""),
      data: { url: text(payload.url, "") },
    }),
  );
});

/** The address to open: `url` when it is inside this app, else the app's first screen. */
function target(url) {
  const scope = self.registration.scope;
  try {
    const resolved = new URL(url, self.location.origin);
    if (url && resolved.href.startsWith(scope)) return resolved.href;
  } catch {
    // an address that does not parse opens the first screen too
  }
  return scope + "s";
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const data = event.notification.data;
  const href = target(data && typeof data.url === "string" ? data.url : "");
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      const own = windows.filter((client) => client.url.startsWith(self.registration.scope));
      const open = own.find((client) => client.url === href) || own[0];
      if (!open || typeof open.navigate !== "function") return self.clients.openWindow(href);
      // A window this worker does not control yet refuses to be moved.
      return open.navigate(href).then(
        (client) => (client || open).focus(),
        () => self.clients.openWindow(href),
      );
    }),
  );
});

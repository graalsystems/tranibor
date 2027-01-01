// SPDX-License-Identifier: Apache-2.0
// The console's service worker (S89-45, ADR 0194 §7). It only notifies.
//
// It listens to `push` and `notificationclick`, and to nothing else. It has no `fetch` listener, so every request
// goes to the network as if it were absent; it opens no cache, imports no script and makes no request of its own.
// A notification carries no action: the decision is taken in the console, in the person's session, with the fresh
// authentication it asks for. What it shows is a kind's title and one line of references: the payload never holds
// the content of what waits.
"use strict";

const HOME = "/";

self.addEventListener("push", (event) => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch {
    payload = {};
  }
  const text = (value, fallback) => (typeof value === "string" && value !== "" ? value : fallback);
  const ref = payload && typeof payload.ref === "object" && payload.ref !== null ? payload.ref : {};
  const options = {
    body: text(payload.line, ""),
    icon: "/icon.svg",
    // One notification per thing that waits: a second push for it replaces the first.
    tag: text(ref.kind, "tranibor") + ":" + text(ref.id, ""),
    data: { url: text(payload.url, HOME) },
  };
  event.waitUntil(self.registration.showNotification(text(payload.title, "Tranibor"), options));
});

/** The console address to open: `url` resolved against this worker's own origin; any other origin opens home. */
function target(url) {
  try {
    const resolved = new URL(url, self.location.origin);
    if (resolved.origin === self.location.origin) return resolved.href;
  } catch {
    // an address that does not parse is home too
  }
  return new URL(HOME, self.location.origin).href;
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const data = event.notification.data;
  const href = target(data && typeof data.url === "string" ? data.url : HOME);
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((all) => {
      // An app that is open (`/a/`, ADR 0391) is not the console's: a console notice never replaces it.
      const windows = all.filter((client) => !new URL(client.url).pathname.startsWith("/a/"));
      const open = windows.find((client) => client.url === href) || windows[0];
      if (open && typeof open.navigate === "function") {
        return open.navigate(href).then((client) => (client || open).focus());
      }
      if (open) return open.focus();
      return self.clients.openWindow(href);
    }),
  );
});

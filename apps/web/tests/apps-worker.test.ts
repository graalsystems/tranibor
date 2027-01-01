// SPDX-License-Identifier: Apache-2.0
// @vitest-environment node
/**
 * What runs outside a page for an app (S112-30): the two workers and their windows (an app's notice opens a
 * window of that app, and the console's never takes over an app that is open), and the proxy's mark.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { runInNewContext } from "node:vm";
import { NextRequest } from "next/server";
import { describe, expect, it, vi } from "vitest";

const ORIGIN = "https://console.test";

function worker(file: string, scope: string, addresses: string[]) {
  const windows = addresses.map((path) => {
    const client = {
      url: ORIGIN + path,
      focus: vi.fn(async () => client),
      navigate: vi.fn(async (_: string) => client),
    };
    return client;
  });
  const listeners: Record<string, (event: unknown) => void> = {};
  const openWindow = vi.fn(async (_: string) => null);
  const showNotification = vi.fn(async (..._: unknown[]) => undefined);
  const self = {
    location: { origin: ORIGIN },
    registration: { scope: ORIGIN + scope, showNotification },
    clients: { matchAll: async () => windows, openWindow },
    addEventListener: (name: string, listener: (event: unknown) => void) => {
      listeners[name] = listener;
    },
  };
  runInNewContext(readFileSync(join(import.meta.dirname, "../public", file), "utf8"), { self, URL });
  const fire = async (name: string, event: object) => {
    let done: unknown;
    listeners[name]?.({ ...event, waitUntil: (p: unknown) => (done = p) });
    await done;
  };
  const click = (url: string) => fire("notificationclick", { notification: { close: () => {}, data: { url } } });
  return { windows, openWindow, showNotification, listeners, fire, click };
}

const APP = "/a/acme/north/";

describe("an app's worker", () => {
  it("only notifies: no request is its own", () => {
    const { listeners } = worker("app-sw.js", APP, []);
    expect(Object.keys(listeners).sort()).toEqual(["notificationclick", "push"]);
  });

  it("reuses a window of its app", async () => {
    const w = worker("app-sw.js", APP, ["/projects", "/a/acme/south/s", "/a/acme/north/account"]);
    await w.click("/a/acme/north/s/reminders");
    expect(w.windows[2]!.navigate).toHaveBeenCalledWith(`${ORIGIN}/a/acme/north/s/reminders`);
    expect(w.windows[2]!.focus).toHaveBeenCalled();
    expect(w.windows[0]!.navigate).not.toHaveBeenCalled();
    expect(w.windows[1]!.navigate).not.toHaveBeenCalled();
    expect(w.openWindow).not.toHaveBeenCalled();
  });

  it("never takes a console's window, nor another app's", async () => {
    const w = worker("app-sw.js", APP, ["/projects", "/a/acme/north-two/s"]);
    await w.click("/a/acme/north/s/reminders");
    for (const client of w.windows) expect(client.navigate).not.toHaveBeenCalled();
    expect(w.openWindow).toHaveBeenCalledWith(`${ORIGIN}/a/acme/north/s/reminders`);
  });

  it("opens its app's first screen for an address outside it", async () => {
    for (const url of ["/projects", "https://elsewhere.test/a/acme/north/s", "/a/acme/north/../south/s"]) {
      const w = worker("app-sw.js", APP, []);
      await w.click(url);
      expect(w.openWindow).toHaveBeenCalledWith(`${ORIGIN}/a/acme/north/s`);
    }
  });

  it("opens a window when the one found cannot be moved", async () => {
    const w = worker("app-sw.js", APP, ["/a/acme/north/s"]);
    w.windows[0]!.navigate.mockRejectedValue(new TypeError("not controlled"));
    await w.click("/a/acme/north/s/reminders");
    expect(w.openWindow).toHaveBeenCalledWith(`${ORIGIN}/a/acme/north/s/reminders`);
  });

  it("shows what a push says, one per thing that waits", async () => {
    const w = worker("app-sw.js", APP, []);
    const payload = { title: "Field desk", line: "2 wait", url: "/a/acme/north/s", ref: { kind: "app_decisions", id: "1" } };
    await w.fire("push", { data: { json: () => payload } });
    expect(w.showNotification).toHaveBeenCalledWith("Field desk", expect.objectContaining({ body: "2 wait", tag: "app_decisions:1" }));
  });
});

describe("the console's worker", () => {
  it("skips the windows of the apps", async () => {
    const w = worker("sw.js", "/", ["/a/acme/north/s", "/projects"]);
    await w.click("/inbox");
    expect(w.windows[0]!.navigate).not.toHaveBeenCalled();
    expect(w.windows[1]!.navigate).toHaveBeenCalledWith(`${ORIGIN}/inbox`);
  });

  it("opens a window when only apps are open", async () => {
    const w = worker("sw.js", "/", ["/a/acme/north/s"]);
    await w.click("/inbox");
    expect(w.windows[0]!.navigate).not.toHaveBeenCalled();
    expect(w.openWindow).toHaveBeenCalledWith(`${ORIGIN}/inbox`);
  });
});

describe("the proxy's mark", () => {
  const marked = async (path: string, sent: Record<string, string> = {}) => {
    const { proxy } = await import("@/proxy");
    const response = await proxy(new NextRequest(`${ORIGIN}${path}`, { headers: sent }));
    const names = (response.headers.get("x-middleware-override-headers") ?? "").split(",");
    // The list is of what the page receives: it holds what the browser sent, unless removed.
    expect(names).toContain("x-nonce");
    return ["x-app", "x-embed"].filter((name) => names.includes(name));
  };

  it("is written for an address under /a/, whatever the browser sent", async () => {
    expect(await marked("/a/acme/north/s")).toEqual(["x-app"]);
    expect(await marked("/projects", { "x-app": "1", "x-embed": "1", "x-kept": "1" })).toEqual([]);
    expect(await marked("/admin", { "x-app": "1" })).toEqual([]);
    expect(await marked("/a/acme/north/s", { "x-embed": "1" })).toEqual(["x-app"]);
  });

  it("is not skipped by a prefetch under /a/, nor when the browser sends a mark itself", async () => {
    const { config } = await import("@/proxy");
    const entries = config.matcher as { source: string; missing?: unknown; has?: { key: string }[] }[];
    expect(entries).toContainEqual({ source: "/a/:path*" });
    for (const key of ["x-app", "x-embed"])
      expect(entries.some((e) => !e.missing && e.has?.[0]?.key === key)).toBe(true);
  });
});

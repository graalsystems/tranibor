// @vitest-environment node
import { readFileSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { describe, expect, it, vi } from "vitest";

/** The worker as the browser runs it: its source, in a scope that records what it registers and what it asks of it. */
const SOURCE = readFileSync(path.join(__dirname, "..", "public", "sw.js"), "utf8");
const ORIGIN = "https://tranibor.example";

type Listener = (event: unknown) => void;

function load() {
  const listeners = new Map<string, Listener>();
  const shown: { title: string; options: Record<string, unknown> }[] = [];
  const opened: string[] = [];
  const navigated: string[] = [];
  const focused: string[] = [];
  let windows: { url: string; navigate?: (u: string) => Promise<unknown>; focus: () => Promise<unknown> }[] = [];
  const self = {
    location: { origin: ORIGIN },
    addEventListener: (name: string, listener: Listener) => listeners.set(name, listener),
    registration: {
      showNotification: async (title: string, options: Record<string, unknown>) => void shown.push({ title, options }),
    },
    clients: {
      matchAll: async () => windows,
      openWindow: async (url: string) => void opened.push(url),
    },
  };
  vm.runInNewContext(SOURCE, { self, URL, console });
  return {
    listeners,
    shown,
    opened,
    navigated,
    focused,
    setWindows(urls: string[]) {
      windows = urls.map((url) => ({
        url,
        navigate: async (u: string) => {
          navigated.push(u);
          return { focus: async () => void focused.push(u) };
        },
        focus: async () => void focused.push(url),
      }));
    },
  };
}

async function push(worker: ReturnType<typeof load>, body: unknown) {
  const waits: Promise<unknown>[] = [];
  worker.listeners.get("push")!({
    data: { json: () => (body instanceof Error ? (() => { throw body; })() : body) },
    waitUntil: (p: Promise<unknown>) => waits.push(p),
  });
  await Promise.all(waits);
}

async function click(worker: ReturnType<typeof load>, data: unknown) {
  const waits: Promise<unknown>[] = [];
  const close = vi.fn();
  worker.listeners.get("notificationclick")!({
    notification: { data, close },
    waitUntil: (p: Promise<unknown>) => waits.push(p),
  });
  await Promise.all(waits);
  return close;
}

describe("the console's service worker only notifies (ADR 0194 §7)", () => {
  it("listens to push and notificationclick, and to nothing else", () => {
    expect([...load().listeners.keys()].sort()).toEqual(["notificationclick", "push"]);
  });

  it("has no fetch handler, opens no cache, imports no script and makes no request of its own", () => {
    const code = SOURCE.replace(/\/\/.*$/gm, "");
    for (const forbidden of [/\bfetch\b/, /\bcaches\b/, /importScripts/, /XMLHttpRequest/, /sendBeacon/, /WebSocket/]) {
      expect(code, String(forbidden)).not.toMatch(forbidden);
    }
  });

  it("shows the title and the line, with no action, and one notification per thing that waits", async () => {
    const worker = load();
    await push(worker, {
      title: "A step waits for your decision",
      line: "billing-api / BIL-12",
      ref: { kind: "human_step", id: "r1" },
      url: "/p/billing-api/items/i1#decision",
    });
    expect(worker.shown).toHaveLength(1);
    const { title, options } = worker.shown[0]!;
    expect(title).toBe("A step waits for your decision");
    expect(options.body).toBe("billing-api / BIL-12");
    expect(options.tag).toBe("human_step:r1");
    expect(options).not.toHaveProperty("actions");
    expect(options.data).toEqual({ url: "/p/billing-api/items/i1#decision" });
  });

  it("still shows something when the payload is not readable", async () => {
    const worker = load();
    await push(worker, new Error("not json"));
    expect(worker.shown).toHaveLength(1);
    expect(worker.shown[0]!.title).toBe("Tranibor");
  });

  it("opens the item on a click, in a new window when none is open", async () => {
    const worker = load();
    const close = await click(worker, { url: "/p/billing-api/items/i1#decision" });
    expect(close).toHaveBeenCalled();
    expect(worker.opened).toEqual([`${ORIGIN}/p/billing-api/items/i1#decision`]);
  });

  it("focuses and navigates an open window instead of opening another", async () => {
    const worker = load();
    worker.setWindows([`${ORIGIN}/inbox`]);
    await click(worker, { url: "/p/billing-api/items/i1#decision" });
    expect(worker.opened).toEqual([]);
    expect(worker.navigated).toEqual([`${ORIGIN}/p/billing-api/items/i1#decision`]);
    expect(worker.focused).toEqual([`${ORIGIN}/p/billing-api/items/i1#decision`]);
  });

  it.each(["https://evil.example/phish", "//evil.example/x", "javascript:alert(1)", 42, undefined])(
    "an address on another origin (%s) opens the console's home",
    async (url) => {
      const worker = load();
      await click(worker, { url });
      expect(worker.opened).toEqual([`${ORIGIN}/`]);
    },
  );
});

describe("the web manifest", () => {
  const manifest = JSON.parse(readFileSync(path.join(__dirname, "..", "public", "manifest.webmanifest"), "utf8"));

  it("makes a standalone web app of the whole console, which iOS needs to deliver Web Push", () => {
    expect(manifest).toMatchObject({ display: "standalone", start_url: "/", scope: "/" });
    expect(manifest.name).toBeTruthy();
    expect(manifest.icons.length).toBeGreaterThan(0);
  });
});

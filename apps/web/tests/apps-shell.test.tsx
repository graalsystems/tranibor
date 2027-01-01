// SPDX-License-Identifier: Apache-2.0
/**
 * The shell of an app (S112-30): what a person of an app sees around their screens, how they come in, and
 * what that never asks the console.
 */
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MyApp } from "@tranibor/contracts/api";

const router = { replace: vi.fn(), push: vi.fn() };
let pathname = "/a/acme/north/s";
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => pathname,
}));
vi.mock("@/components/apps/registry", () => ({
  BlockView: ({ block }: { block: { id: string } }) => (
    <label>
      {`block ${block.id}`}
      <input aria-label={`field ${block.id}`} />
    </label>
  ),
  AppPage: ({ screen: s }: { screen: { id: string } }) => <p>{`page ${s.id}`}</p>,
  PhoneSettings: () => <p>phone settings</p>,
}));

import { SignedApp } from "@/components/apps/shell/frame";
import { ScreenView } from "@/components/apps/shell/screen-view";
import { Account } from "@/components/apps/shell/account";
import { Join } from "@/components/apps/shell/join";
import { SignIn } from "@/components/apps/shell/sign-in";
import { appStoredName } from "@/lib/stored-names";

const ME: MyApp = {
  org: "acme",
  slug: "north",
  name: "Field desk",
  customer: "North workshop",
  partner: "Partner Ltd",
  look: { colour: "#fde047" },
  language: "en",
  currency: "EUR",
  time_zone: "Europe/Paris",
  version: "1.0.0",
  digest: "d1",
  role: "owner",
  features: [],
  screens: [
    { id: "today", title: "Today", icon: "sun", tab: true, page: false, waiting: 0 },
    { id: "reminders", title: "Reminders", icon: "euro", tab: true, page: false, waiting: 3 },
    { id: "hidden", title: "Hidden", tab: false, page: false, waiting: 0 },
  ],
};
const SCREEN = {
  id: "today",
  title: "Today",
  read_at: "2026-12-28T09:00:00Z",
  blocks: [
    { id: "due", type: "total" },
    { id: "new", type: "start" },
    { id: "ask", type: "conversation" },
  ],
};
const PUBLIC = { name: "Field desk", customer: "North workshop", partner: "Partner Ltd", language: "en" };
const ACCOUNT = {
  email: "owner@example.org",
  role: "owner",
  sessions: [
    { id: "s1", current: true, name: "This phone", opened_at: "2026-12-28T08:00:00Z" },
    { id: "s2", current: false, name: "Old laptop", opened_at: "2026-11-01T08:00:00Z" },
  ],
  partner: { name: "Partner Ltd", people: ["Sam Partner"] },
  others: [],
  copies: [],
};

type Reply = Response | Error;
let replies: Record<string, () => Reply>;
let asked: { method: string; url: string; body?: string }[];
const json = (body: unknown, status = 200) => Response.json(body as object, { status });
const none = (status = 204) => new Response(null, { status });
const BASE = "/api/v1/me/apps/acme/north";
const OPEN = "/api/v1/public/apps/acme/north";

beforeEach(() => {
  pathname = "/a/acme/north/s";
  router.replace.mockReset();
  asked = [];
  replies = {
    [`GET ${BASE}`]: () => json(ME),
    [`GET ${BASE}/screens/today`]: () => json(SCREEN),
    [`GET ${BASE}/screens/reminders`]: () => json({ ...SCREEN, id: "reminders", title: "Reminders", blocks: [] }),
    [`GET ${BASE}/account`]: () => json(ACCOUNT),
    [`GET ${BASE}/push-subscriptions`]: () => json({ public_key: null, items: [] }),
    [`GET ${OPEN}`]: () => json(PUBLIC),
    [`POST ${OPEN}/join`]: () => json({ app: { org: "acme", slug: "north", name: "Field desk", customer: "North workshop" } }),
    [`POST ${OPEN}/sign-in-codes`]: () => none(202),
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      asked.push({ method, url, body: typeof init?.body === "string" ? init.body : undefined });
      const reply = replies[`${method} ${url}`]?.() ?? json({ title: "Not found" }, 404);
      if (reply instanceof Error) throw reply;
      return reply;
    }),
  );
  vi.spyOn(navigator, "language", "get").mockReturnValue("en-US");
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/");
  document.documentElement.removeAttribute("style");
});

const signed = (children = <ScreenView />) => (
  <SignedApp org="acme" app="north">
    {children}
  </SignedApp>
);
const appRoutesOnly = () => {
  for (const { url } of asked) expect(url).toMatch(/^\/api\/v1\/(me\/apps|public\/apps)\//);
};

describe("an app's screen", () => {
  it("is drawn in its frame, with tabs that count what waits, and asks the console nothing", async () => {
    render(signed());
    expect(await screen.findByText("block due")).toBeInTheDocument();
    // Every type through the one component that chooses by type.
    expect(screen.getByText("block new")).toBeInTheDocument();
    expect(screen.getByText("block ask")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Today" })).toBeInTheDocument();
    expect(screen.getByRole("banner")).toHaveTextContent("North workshop");
    const tabs = within(screen.getByRole("navigation"));
    expect(tabs.getByRole("link", { name: "Today" })).toHaveAttribute("aria-current", "page");
    expect(tabs.getByRole("link", { name: /Reminders.*3 waiting/ })).toHaveAttribute("href", "/a/acme/north/s/reminders");
    expect(tabs.queryByRole("link", { name: "Hidden" })).toBeNull();
    expect(screen.getByRole("link", { name: "Account" })).toHaveAttribute("href", "/a/acme/north/account");
    appRoutesOnly();
    expect(asked.some(({ url }) => url === "/api/v1/me")).toBe(false);
  });

  it("takes the app's colour, with a text that reads on it", async () => {
    render(signed());
    await screen.findByText("block due");
    const style = document.documentElement.style;
    expect(style.getPropertyValue("--g-primary")).toBe("#fde047");
    expect(style.getPropertyValue("--g-primary-foreground")).toBe("#000000");
  });

  it("is in the app's language while the browser says another", async () => {
    replies[`GET ${BASE}`] = () => json({ ...ME, language: "fr" });
    render(signed());
    await screen.findByText("block due");
    expect(screen.getByRole("link", { name: "Compte" })).toBeInTheDocument(); // lang: fr-ok
    expect(document.documentElement.lang).toBe("fr");
  });

  it("draws a partner's page through the registry", async () => {
    replies[`GET ${BASE}`] = () => json({ ...ME, screens: [{ ...ME.screens[0]!, page: true }] });
    render(signed());
    expect(await screen.findByText("page today")).toBeInTheDocument();
    expect(screen.queryByText("block due")).toBeNull();
  });

  it("shows the app's sign-in on a 401, never the console's", async () => {
    const assign = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({ ...window.location, pathname: "/a/acme/north/s", assign });
    replies[`GET ${BASE}`] = () => json({ title: "Sign in" }, 401);
    render(signed());
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/a/acme/north/sign-in"));
    expect(assign).not.toHaveBeenCalled();
  });

  it("says an app is not open to the person, and offers another address", async () => {
    replies[`GET ${BASE}`] = () => json({ title: "Not found" }, 404);
    render(signed());
    expect(await screen.findByText("This app is not open to you")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in with another address" })).toHaveAttribute("href", "/a/acme/north/sign-in");
  });

  it("shows the partner's name and nothing else when the app is suspended", async () => {
    replies[`GET ${BASE}`] = () => json({ title: "Suspended", code: "app_suspended", detail: "Partner Ltd" }, 409);
    render(signed());
    expect(await screen.findByRole("heading", { name: "Partner Ltd" })).toBeInTheDocument();
    expect(screen.getByRole("main").textContent).toBe("Partner Ltd");
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  const lose = () => {
    replies[`GET ${BASE}`] = () => new TypeError("Failed to fetch");
    replies[`GET ${BASE}/screens/today`] = () => new TypeError("Failed to fetch");
  };
  const mend = () => {
    replies[`GET ${BASE}`] = () => json(ME);
    replies[`GET ${BASE}/screens/today`] = () => json(SCREEN);
  };
  const look = () => act(() => void document.dispatchEvent(new Event("visibilitychange")));

  it("says there is no network and leaves what is being typed usable and unchanged", async () => {
    render(signed());
    const field = await screen.findByLabelText("field due");
    fireEvent.change(field, { target: { value: "half a sentence" } });
    lose();
    look();
    expect(await screen.findByRole("status")).toHaveTextContent(/No network\. Shown as of \d/);
    expect(screen.getByLabelText("field due")).toBe(field);
    expect(field).toHaveValue("half a sentence");
    expect(field).toBeEnabled();
    expect(field.closest("fieldset")).toBeNull();
    // The browser saying it is online is not a read: the line stays while reads fail.
    act(() => void window.dispatchEvent(new Event("online")));
    await new Promise((done) => setTimeout(done, 20));
    expect(screen.getByRole("status")).toBeInTheDocument();
  });

  it("reads every ten seconds without network, not while hidden, until a read succeeds", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let visibility: DocumentVisibilityState = "visible";
    vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
    const reads = () => asked.filter(({ url }) => url === BASE).length;
    const pass = async (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
    try {
      render(signed());
      await screen.findByText("block due");
      lose();
      look();
      await screen.findByRole("status");
      const first = reads();
      await pass(10_000);
      await waitFor(() => expect(reads()).toBe(first + 1));

      visibility = "hidden";
      const hidden = reads();
      await pass(40_000);
      expect(reads()).toBe(hidden);

      visibility = "visible";
      mend();
      await pass(10_000);
      await waitFor(() => expect(screen.queryByRole("status")).toBeNull());
      const after = reads();
      await pass(30_000);
      expect(reads()).toBe(after);
    } finally {
      vi.useRealTimers();
    }
  });

  it("reads again on a signal of the stream, and every two minutes", async () => {
    let signal: () => void = () => {};
    let at = "";
    vi.stubGlobal(
      "EventSource",
      class {
        constructor(url: string) {
          at = url;
        }
        addEventListener(_: string, listener: () => void) {
          signal = listener;
        }
        close() {}
      },
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      render(signed());
      await screen.findByText("block due");
      expect(at).toBe(`${BASE}/events/stream`);
      const reads = () => asked.filter(({ url }) => url === `${BASE}/screens/today`).length;
      const first = reads();
      act(() => signal());
      await waitFor(() => expect(reads()).toBe(first + 1));
      act(() => void vi.advanceTimersByTime(120_000));
      await waitFor(() => expect(reads()).toBe(first + 2));
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("the account screen", () => {
  beforeEach(() => {
    pathname = "/a/acme/north/account";
  });

  it("says who one is, ends a session and shows who can see one's data", async () => {
    replies[`DELETE ${BASE}/sessions/s2`] = () => none();
    render(signed(<Account />));
    expect(await screen.findByText("owner@example.org")).toBeInTheDocument();
    expect(screen.getByText("Sam Partner")).toBeInTheDocument();
    expect(screen.getByText("phone settings")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "End Old laptop" }));
    await waitFor(() => expect(asked.some((r) => r.method === "DELETE" && r.url === `${BASE}/sessions/s2`)).toBe(true));
  });

  it("names the others of the app, since when, and says whom to ask for a copy", async () => {
    const others = [
      { name: "Alex Admin", role: "owner", since: "2026-12-20T08:00:00Z" },
      { name: "", role: "viewer", since: "2026-12-01T08:00:00Z", until: "2026-12-05T08:00:00Z" },
    ];
    replies[`GET ${BASE}/account`] = () => json({ ...ACCOUNT, others });
    render(signed(<Account />));
    expect(await screen.findByText(/^Alex Admin, Owner, since .*20.*2026$/)).toBeInTheDocument();
    expect(screen.getByText(/^Somebody without a name, Read only, since .*, until .*2026$/)).toBeInTheDocument();
    expect(screen.getByText("To get a copy of your data, ask Partner Ltd.")).toBeInTheDocument();
  });

  it("says who took a copy of the data, and when", async () => {
    const copies = [
      { name: "Alex Admin", at: "2026-12-20T08:00:00Z" },
      { name: "", at: "2026-12-01T08:00:00Z" },
    ];
    replies[`GET ${BASE}/account`] = () => json({ ...ACCOUNT, copies });
    render(signed(<Account />));
    expect(await screen.findByRole("heading", { name: "Copies taken of my data" })).toBeInTheDocument();
    expect(screen.getByText(/^Alex Admin, .*20.*2026$/)).toBeInTheDocument();
    expect(screen.getByText(/^Somebody without a name, .*2026$/)).toBeInTheDocument();
  });

  it("leaves out what the account route does not serve yet", async () => {
    replies[`GET ${BASE}/account`] = () => json({ title: "Not found" }, 404);
    render(signed(<Account />));
    expect(await screen.findByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.queryByText("Who can see my data")).toBeNull();
    expect(screen.queryByText("This app is not open to you")).toBeNull();
  });

  it("signs out, and forgets what this app kept in the browser, and no other's", async () => {
    replies[`POST ${BASE}/sign-out`] = () => none();
    window.localStorage.setItem(appStoredName("acme", "north", "hint"), "1");
    window.sessionStorage.setItem(appStoredName("acme", "north", "draft"), "1");
    window.sessionStorage.setItem(appStoredName("acme", "south", "draft"), "1");
    render(signed(<Account />));
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/a/acme/north/sign-in"));
    expect(window.localStorage.length).toBe(0);
    expect(Object.keys(window.sessionStorage)).toEqual([appStoredName("acme", "south", "draft")]);
  });
});

describe("the invitation", () => {
  const TOKEN = "invitation-token-0123456789";
  beforeEach(() => window.history.replaceState(null, "", `/a/acme/north/join#${TOKEN}`));
  const joins = () => asked.filter(({ url }) => url === `${OPEN}/join`);

  it("leaves the address at once, and is used only when the person presses Open", async () => {
    render(<Join org="acme" app="north" />);
    expect(window.location.hash).toBe("");
    expect(await screen.findByRole("heading", { name: "Field desk" })).toBeInTheDocument();
    expect(screen.getByText(/Partner Ltd invites you/)).toBeInTheDocument();
    await new Promise((done) => setTimeout(done, 20));
    expect(joins()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/a/acme/north/s"));
    expect(joins()).toHaveLength(1);
    expect(JSON.parse(joins()[0]!.body!)).toMatchObject({ token: TOKEN, client: "browser" });
    appRoutesOnly();
  });

  it("says a used link cannot be used, and leads to the sign-in", async () => {
    replies[`POST ${OPEN}/join`] = () => json({ title: "No", code: "invitation_not_usable" }, 422);
    render(<Join org="acme" app="north" />);
    fireEvent.click(await screen.findByRole("button", { name: "Open" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This link can no longer be used");
    expect(screen.getByRole("link", { name: "Sign in with your address" })).toHaveAttribute("href", "/a/acme/north/sign-in");
  });
});

describe("the sign-in", () => {
  it("sends the code at its sixth digit, and empties and focuses it after a refusal", async () => {
    replies[`POST ${OPEN}/sign-in`] = () => json({ title: "No", code: "code_not_usable" }, 422);
    render(<SignIn org="acme" app="north" />);
    fireEvent.change(await screen.findByLabelText("Your e-mail address"), { target: { value: "owner@example.org" } });
    fireEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    const code = await screen.findByLabelText("The six digits");
    expect(code).toHaveAttribute("inputmode", "numeric");
    expect(code).toHaveAttribute("autocomplete", "one-time-code");
    fireEvent.change(code, { target: { value: "12345" } });
    expect(asked.some(({ url }) => url === `${OPEN}/sign-in`)).toBe(false);
    fireEvent.change(code, { target: { value: "123456" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("This code does not work");
    expect(asked.filter(({ url }) => url === `${OPEN}/sign-in`)).toHaveLength(1);
    expect(code).toHaveValue("");
    await waitFor(() => expect(code).toHaveFocus());

    replies[`POST ${OPEN}/sign-in`] = () => json({ app: {} });
    fireEvent.change(code, { target: { value: "654 321" } });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/a/acme/north/s"));
    appRoutesOnly();
  });
});

describe("an app's notifications", () => {
  const registration = (scope: string) => {
    const subscription = {
      toJSON: () => ({ endpoint: "https://push.test/1", keys: { p256dh: "p", auth: "a" } }),
      unsubscribe: vi.fn(async () => true),
    };
    let held: typeof subscription | null = null;
    return {
      scope: `${window.location.origin}${scope}`,
      active: {},
      subscription,
      pushManager: {
        getSubscription: async () => held,
        subscribe: async () => (held = subscription),
      },
    };
  };

  it("are a worker and a subscription of the app's own, and leave the console's alone", async () => {
    const console_ = registration("/");
    await console_.pushManager.subscribe();
    let own: ReturnType<typeof registration> | null = null;
    const register = vi.fn(async (_: string, options: { scope: string }) => (own = registration(options.scope)));
    vi.stubGlobal("Notification", { permission: "granted", requestPermission: async () => "granted" });
    vi.stubGlobal("PushManager", class {});
    Object.defineProperty(navigator, "serviceWorker", {
      configurable: true,
      // As a browser: the best scope that holds the address, the console's when the app has none.
      value: { register, getRegistration: async () => own ?? console_ },
    });
    replies[`GET ${BASE}/push-subscriptions`] = () => json({ public_key: "BAAA", items: [] });
    replies[`POST ${BASE}/push-subscriptions`] = () => json({ id: "d1" }, 201);
    replies[`DELETE ${BASE}/push-subscriptions/d1`] = () => none();
    try {
      pathname = "/a/acme/north/account";
      render(signed(<Account />));
      fireEvent.click(await screen.findByRole("button", { name: "Turn on" }));
      const off = await screen.findByRole("button", { name: "Turn off" });
      expect(register).toHaveBeenCalledWith("/app-sw.js", { scope: "/a/acme/north/" });
      fireEvent.click(off);
      await waitFor(() => expect(asked.some((r) => r.method === "DELETE")).toBe(true));
      expect(own!.subscription.unsubscribe).toHaveBeenCalled();
      expect(console_.subscription.unsubscribe).not.toHaveBeenCalled();
      appRoutesOnly();
    } finally {
      delete (navigator as { serviceWorker?: unknown }).serviceWorker;
    }
  });
});

describe("an iPhone", () => {
  it("is told once how to add the app to its home screen", async () => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)");
    const first = render(signed());
    fireEvent.click(await screen.findByRole("button", { name: "Got it" }));
    expect(screen.queryByText("Put this app on your home screen")).toBeNull();
    first.unmount();
    render(signed());
    await screen.findByText("block due");
    expect(screen.queryByText("Put this app on your home screen")).toBeNull();
  });
});

describe("the console's ways stay out of /a/", () => {
  it("sends a 401 under /a/ to no console page, whoever asked", async () => {
    const assign = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({ ...window.location, pathname: "/a/acme/north/s", assign });
    replies["GET /api/v1/anything"] = () => json({}, 401);
    const { request } = await import("@/lib/api");
    await expect(request("/anything")).rejects.toMatchObject({ status: 401 });
    expect(assign).not.toHaveBeenCalled();
  });

  it("loads the console's frame only when it is drawn", () => {
    // A client module the root layout or the root not-found names is downloaded by every page under /a/.
    const src = join(import.meta.dirname, "../src");
    const reach = (entry: string): string[] => {
      const seen = new Set<string>();
      const client: string[] = [];
      const visit = (path: string) => {
        if (seen.has(path)) return;
        seen.add(path);
        const source = readFileSync(path, "utf8");
        if (/^(\/\/.*\n|\/\*[\s\S]*?\*\/\s*)*"use client";/.test(source)) client.push(path.slice(src.length + 1));
        for (const [, type, specifier] of source.matchAll(/^(?:import|export)\s+(type\s)?(?:[^;"]*?\sfrom\s+)?"([^"]+)"/gm)) {
          if (type || !/^[.@]\/?/.test(specifier!) || specifier!.endsWith(".css")) continue;
          if (!specifier!.startsWith("@/") && !specifier!.startsWith(".")) continue;
          const base = specifier!.startsWith("@/") ? join(src, specifier!.slice(2)) : resolve(dirname(path), specifier!);
          const found = [".ts", ".tsx", "/index.ts", "/index.tsx"].map((end) => base + end).find((file) => {
            try {
              readFileSync(file);
              return true;
            } catch {
              return false;
            }
          });
          if (found) visit(found);
        }
      };
      visit(join(src, entry));
      return client.sort();
    };
    expect(reach("app/layout.tsx")).toEqual(["app/console-root-lazy.tsx"]);
    expect(reach("app/not-found.tsx")).toEqual(["app/not-found.tsx"]);
    const notFound = readFileSync(join(src, "app/not-found.tsx"), "utf8");
    expect(notFound).not.toMatch(/^import .* from "[.@]\//m);
  });
});

describe("the text on an app's colour", () => {
  it("is the one of white and black that reads", async () => {
    const { contrastRatio, hexToRgb, relativeLuminance, textOn } = await import("@/lib/apps/contrast");
    expect(contrastRatio(hexToRgb("#000000"), hexToRgb("#ffffff"))).toBeCloseTo(21, 5);
    expect(contrastRatio(hexToRgb("#ffffff"), hexToRgb("#ffffff"))).toBeCloseTo(1, 5);
    expect(contrastRatio(hexToRgb("#777777"), hexToRgb("#ffffff"))).toBeCloseTo(4.478, 2);
    expect(relativeLuminance(hexToRgb("#ff0000"))).toBeCloseTo(0.2126, 4);
    expect(textOn("#1d4ed8")).toBe("#ffffff");
    expect(textOn("#fde047")).toBe("#000000");
    for (let v = 0; v < 256; v += 1) {
      const hex = `#${v.toString(16).padStart(2, "0").repeat(3)}`;
      expect(contrastRatio(hexToRgb(hex), hexToRgb(textOn(hex)))).toBeGreaterThanOrEqual(4.5);
    }
  });
});

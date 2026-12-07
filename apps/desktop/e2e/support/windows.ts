// The app's windows, as WebDriver lists them: a handle each, told apart by the address they show.
import { browser } from "@wdio/globals";

export type Which = "welcome" | "connect-claude" | "console";

const MATCH: Record<Which, RegExp> = {
  welcome: /\/welcome\.html(\?|#|$)/,
  "connect-claude": /\/connect-claude\.html(\?|#|$)/,
  // The console is the only window on a loopback web address; the two others are the app's own pages.
  console: /^https?:\/\/(127\.0\.0\.1|localhost):\d+\//,
};

/** The windows now open, with their addresses. */
export async function open(): Promise<Map<string, string>> {
  const found = new Map<string, string>();
  for (const handle of await browser.getWindowHandles()) {
    await browser.switchToWindow(handle);
    found.set(handle, await browser.getUrl());
  }
  return found;
}

export async function handleOf(which: Which): Promise<string | undefined> {
  for (const [handle, url] of await open()) {
    if (MATCH[which].test(url)) return handle;
  }
  return undefined;
}

/** Waits for the window, then makes it the one WebDriver talks to. */
export async function focus(which: Which, timeout = 60_000): Promise<string> {
  let found: string | undefined;
  await browser.waitUntil(async () => (found = await handleOf(which)) !== undefined, {
    timeout,
    interval: 500,
    timeoutMsg: `the ${which} window did not open`,
  });
  await browser.switchToWindow(found as string);
  return found as string;
}

export async function isOpen(which: Which): Promise<boolean> {
  return (await handleOf(which)) !== undefined;
}

/** Waits for the window to be gone (a form closes its own window when it is done). */
export async function gone(which: Which, timeout = 60_000): Promise<void> {
  await browser.waitUntil(async () => !(await isOpen(which)), {
    timeout,
    interval: 500,
    timeoutMsg: `the ${which} window did not close`,
  });
}

/** What the window under test answers to a fetch of its own origin: the status and the parsed body. */
export async function fetchInWindow(
  path: string,
  init?: { method?: string; body?: unknown },
): Promise<{ status: number; body: unknown }> {
  return browser.executeAsync(
    (target: string, options: { method?: string; body?: unknown } | undefined, done: (value: never) => void) => {
      fetch(target, {
        method: options?.method ?? "GET",
        headers: { "content-type": "application/json", accept: "application/json" },
        body: options?.body === undefined ? undefined : JSON.stringify(options.body),
        credentials: "same-origin",
      })
        .then(async (answer) => ({ status: answer.status, body: await answer.json().catch(() => null) }))
        .then(done as (value: unknown) => void, (error) => (done as (value: unknown) => void)({ status: 0, body: String(error) }));
    },
    path,
    init,
  ) as Promise<{ status: number; body: unknown }>;
}

/** What a window's page can reach of the app's commands: the answer of one `invoke`, never throwing. */
export async function invokeFromPage(command: string, args: Record<string, unknown> = {}): Promise<string> {
  return browser.executeAsync(
    (name: string, payload: Record<string, unknown>, done: (value: string) => void) => {
      const internals = (window as unknown as { __TAURI_INTERNALS__?: { invoke?: (c: string, a: unknown) => Promise<unknown> } })
        .__TAURI_INTERNALS__;
      if (!internals || typeof internals.invoke !== "function") return done("no bridge");
      internals.invoke(name, payload).then(
        () => done("accepted"),
        (refusal: unknown) => done(`refused: ${String(refusal)}`),
      );
    },
    command,
    args,
  ) as Promise<string>;
}

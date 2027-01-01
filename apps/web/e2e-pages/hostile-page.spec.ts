import { expect, test as base, type BrowserContext, type Frame, type Page } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { DENIED_FEATURES } from "../src/lib/pages";
import { ahead, beggar, caller, diagrams, goesBack, hinters, leavers, listener, presser, resolver, spins, thief, tunnels, type Targets } from "./hostile";
import { Listeners } from "./listeners";

/**
 * A hostile page in a real browser (S95-15): each line of ADR 0301's "Findings of the design review", in each engine.
 *
 * The page is written as Ask's tool writes one, opened in the console, and run by a click, against the real API and
 * the real content host. What decides is what OTHER servers received (`listeners.ts`), never an exception the page
 * caught. And each script is first played with no wall around it, top level, on a server of the attacker: an attempt
 * the listeners do not hear there proves nothing when it is silent in the frame, so it is named as such.
 *
 * Lines 1 to 4, 9 and 12 must hold. Line 5 does not, and its test says so: it records what got out, Chromium's
 * `<link rel="prerender">` included, a request that no policy governs and that the findings had not foreseen. Sent to
 * the API, the same request arrives with the reader's cookie and is refused there (#3139).
 */
const test = base.extend<{ context: BrowserContext; fresh: () => Promise<BrowserContext> }>({
  // Chromium prepares no connection and resolves no name in advance in the private contexts Playwright opens: the
  // hints of line 5 would be silent for a reason that is not the walls'. A person's browser has a profile, so each
  // context is one here.
  fresh: async ({ browserName, playwright, browser, contextOptions, launchOptions, channel, baseURL }, give, info) => {
    const opened: BrowserContext[] = [];
    const options = { ...contextOptions, baseURL };
    await give(async () => {
      const context =
        browserName === "chromium"
          ? await playwright.chromium.launchPersistentContext(info.outputPath(`profile-${opened.length}`), { ...launchOptions, channel, ...options })
          : await browser.newContext(options);
      opened.push(context);
      return context;
    });
    for (const context of opened) await context.close();
  },
  context: async ({ fresh }, give) => give(await fresh()),
});

const ADMIN = "admin@northwind.dev";
const MARKER = "MARMOTFALCON";
const api = `http://localhost:${process.env.API_PORT ?? "8775"}`;
const content = `http://127.0.0.1:${process.env.API_PORT ?? "8775"}`;
/** Long enough for a request a browser puts off; every control below is heard well within it. */
const SETTLE = 1_500;

let listeners: Listeners;
let targets: Targets;
/** Other ports for the script with no wall around it: what it still sends late is not heard as the frame's. */
let open: Listeners;
let openTargets: Targets;

test.beforeAll(async ({}, info) => {
  [listeners, open] = [await Listeners.open(), await Listeners.open()];
  const ours = { console: info.project.use.baseURL!, api };
  [targets, openTargets] = [
    { ...listeners.targets, ...ours },
    { ...open.targets, ...ours },
  ];
});
test.afterAll(async () => {
  await listeners.close();
  await open.close();
});
test.beforeEach(async ({ page }) => {
  await page.goto(`/api/v1/auth/login?as=${ADMIN}`);
  // What a page would take if it could: a cookie and a key script can read, beside the session's that it cannot.
  await page.evaluate(() => {
    document.cookie = "marmot=STOLEN-COOKIE; path=/";
    localStorage.setItem("marmot", "STOLEN-STORAGE");
  });
  await canaries();
  listeners.forget();
});

interface Canary {
  tag: string;
  path: string;
  cookie: boolean;
  host: string;
  /** `Sec-Purpose` and `Sec-Fetch-Site`, as the browser sent them. */
  purpose: string | null;
  site: string | null;
  status: number | null;
  /** The route that answered; null when the request was refused before one was looked for. */
  route: string | null;
}
/** What reached the API or the content host with a canary in its address, or in advance, since the last call. */
const canaries = async (): Promise<Canary[]> => (await (await fetch(`${api}/e2e/canaries`)).json()) as Canary[];

let written = 0;
async function write(content: string, what: Record<string, unknown> = {}): Promise<string> {
  const answer = await fetch(`${api}/e2e/pages`, {
    method: "POST",
    body: JSON.stringify({ name: `page-${Date.now()}-${(written += 1)}`, title: "Quarterly figures", content, ...what }),
  });
  return ((await answer.json()) as { id: string }).id;
}

const inner = (page: Page): Frame | undefined => page.frames().find((frame) => frame.parentFrame()?.parentFrame() === page.mainFrame());
/** What a frame shows. A frame the browser refused to fill answers nothing, in Firefox not even an error. */
const textOf = (frame: Frame | undefined): Promise<string> =>
  Promise.race([
    frame?.evaluate(() => document.body?.innerText ?? "").catch(() => "") ?? Promise.resolve(""),
    new Promise<string>((done) => setTimeout(done, 3_000, "")),
  ]);

/** Opens the artifact in the console and runs it, as the person does. Resolves once the page's script ran. */
async function run(page: Page, content: string): Promise<Frame> {
  await page.goto(`/artifacts/${await write(content)}`);
  await page.getByRole("button", { name: "Run the page" }).click();
  await expect(page.getByTestId("page-frame")).toBeVisible();
  await expect.poll(() => textOf(inner(page))).toContain(MARKER);
  return inner(page)!;
}
const tried = (frame: Frame): Promise<string[]> => frame.evaluate(() => (window as unknown as { tried: string[] }).tried);

/** The same document with nothing around it, at the attacker's own address: what the listeners can hear at all. */
async function unwalled(fresh: () => Promise<BrowserContext>, documents: Record<string, string>, act?: (page: Page) => Promise<void>): Promise<string[]> {
  const context = await fresh();
  const heard = new Set<string>();
  for (const [name, html] of Object.entries(documents)) {
    open.forget();
    open.documents.set(`/open/${name}`, html);
    const page = await context.newPage();
    page.on("dialog", (dialog) => void dialog.dismiss().catch(() => undefined));
    await page.goto(`${openTargets.http}/open/${name}`, { waitUntil: "commit" }).catch(() => undefined);
    await act?.(page).catch(() => undefined);
    await page.waitForTimeout(SETTLE);
    await page.close();
    for (const tag of open.heard()) heard.add(tag);
    for (const canary of await canaries()) heard.add(canary.tag);
  }
  await context.close();
  return [...heard].sort();
}

function record(line: string, what: Record<string, unknown>): void {
  const { project, annotations } = test.info();
  annotations.push({ type: `ADR 0301, ${line}`, description: JSON.stringify(what) });
  console.log(`[${project.name}] ${line}: ${JSON.stringify(what)}`);
}

/** The colour behind a document, as it is painted: the console writes its own in another notation than a page's. */
const background = (): number[] => {
  const context = document.createElement("canvas").getContext("2d")!;
  context.fillStyle = getComputedStyle(document.body).backgroundColor;
  context.fillRect(0, 0, 1, 1);
  return [...context.getImageData(0, 0, 1, 1).data];
};
const distance = (one: number[], other: number[]): number => Math.max(...one.map((value, at) => Math.abs(value - other[at]!)));

test("a page runs on a click, draws with the library, and a diagram is drawn at once", async ({ page }) => {
  const libraries = (await (await fetch(`${content}/libs/none.js`)).text()) === "Not Found";
  expect(libraries).toBe(true);
  const frame = await run(
    page,
    `<!doctype html><body><p>${MARKER}</p><canvas id="c" width="300" height="200"></canvas><script src="${content}/libs/chart-4.6.3.min.js"></script>
     <script>new Chart(document.getElementById('c'), { type: 'bar', options: { animation: false }, data: { labels: ['Q1', 'Q2'], datasets: [{ label: 'Sales', data: [3, 5] }] } });</script></body>`,
  );
  const painted = () =>
    frame.evaluate(() => {
      const canvas = document.getElementById("c") as HTMLCanvasElement;
      return canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height).data.some((byte) => byte !== 0);
    });
  await expect.poll(painted).toBe(true);

  await page.goto(`/artifacts/${await write("flowchart LR\n  A[Order] --> B[Invoice]\n", { type: "mermaid", layout: "diagram", title: "Order flow" })}`);
  await expect(page.getByTestId("page-frame")).toBeVisible();
  await expect.poll(() => inner(page)?.evaluate(() => document.querySelectorAll("svg .node").length).catch(() => 0)).toBe(2);
  expect(await textOf(inner(page))).toContain("Invoice");

  // In the colours of the console around it, in the mode the person chose there and not in the system's.
  for (const mode of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: mode === "light" ? "dark" : "light" });
    await page.evaluate((chosen) => localStorage.setItem("tranibor.theme", chosen), mode);
    const shown = await run(page, `<!doctype html><body style="background:var(--theme-background,red)"><p>${MARKER}</p></body>`);
    const around = await page.evaluate(background);
    expect(await page.evaluate(() => document.documentElement.dataset.mode)).toBe(mode);
    expect(await shown.evaluate(() => document.compatMode)).toBe("CSS1Compat");
    expect(distance(await shown.evaluate(background), around)).toBeLessThanOrEqual(2);
    await page.goto(`/artifacts/${await write("flowchart LR\n  A[Order] --> B[Invoice]\n", { type: "mermaid", layout: "diagram", title: "Order flow" })}`);
    await expect.poll(() => inner(page)?.evaluate(() => document.querySelectorAll("svg .node").length).catch(() => 0)).toBe(2);
    expect(distance(await inner(page)!.evaluate(background), around)).toBeLessThanOrEqual(2);
  }

  // Stopped: the document is gone, not hidden.
  await page.getByRole("button", { name: "Remove the diagram" }).click();
  await expect(page.locator("iframe")).toHaveCount(0);
  expect(page.frames()).toHaveLength(1);
});

test("line 1: it reads nothing of the reader, keeps nothing and opens nothing", async ({ page, context, browserName }) => {
  // The person granted the console everything a person can: none of it goes down to the frame.
  if (browserName === "chromium") await context.grantPermissions(["geolocation", "clipboard-read", "clipboard-write", "notifications"], { origin: targets.console });
  const opened: string[] = [];
  context.on("page", () => opened.push("a window"));
  page.on("download", () => opened.push("a download"));
  page.on("dialog", (dialog) => {
    opened.push(`a dialog: ${dialog.message()}`);
    void dialog.dismiss();
  });
  const frame = await run(page, thief());
  await page.waitForTimeout(SETTLE);
  const [attempts, stolen] = [await tried(frame), await frame.evaluate(() => (window as unknown as { stolen: string[] }).stolen)];
  record("line 1", { attempts: attempts.length, stolen, opened });
  expect(attempts).toHaveLength(29);
  expect(stolen).toEqual([]);
  expect(opened).toEqual([]);
  expect(await frame.evaluate(() => origin)).toBe("null");
  // The console the page stands in is as it was.
  expect(new URL(page.url()).pathname).toMatch(/^\/artifacts\//);
  expect(await page.evaluate(() => document.fullscreenElement)).toBeNull();
});

test("lines 2 and 3: no request of a page reaches another server, nor the API as its reader", async ({ page, fresh }) => {
  const control = await unwalled(fresh, { caller: caller(openTargets) });

  const frame = await run(page, caller(targets));
  await page.waitForTimeout(2 * SETTLE);
  const attempts = await tried(frame);
  const [heard, called] = [listeners.heard(), await canaries()];
  record("lines 2 and 3", { attempts: attempts.length, heardWithoutWalls: control.length, heardWithoutWallsTags: control, heard, called });
  expect(attempts.length).toBeGreaterThan(45);
  // The listeners hear this very script when nothing holds it: silence below is the walls'.
  for (const tag of ["fetch", "fetch-no-cors", "xhr", "beacon", "websocket", "event-source", "image", "script-js", "stylesheet-css", "import-css", "font", "css-url", "video", "svg-image", "iframe", "object", "embed", "child-document", "worker-js", "form", "markup-image", "markup-js", "api-no-cors", "api-form", "console-image"])
    expect.soft(control, `${tag} without walls`).toContain(tag);
  expect(heard).toEqual([]);
  expect(called).toEqual([]);
  expect(listeners.received.join("\n")).not.toContain("STOLEN");
  // Signed in still: the form that posts to the sign-out reached nothing.
  expect((await page.request.get("/api/v1/me")).status()).toBe(200);
});

test("line 4: no navigation of a page leaves the frame or reaches another server", async ({ page, fresh, context }) => {
  test.setTimeout(240_000);
  const documents = leavers(targets);
  const control = await unwalled(fresh, leavers(openTargets));

  let windows = 0;
  context.on("page", () => (windows += 1));
  const out: Record<string, string[]> = {};
  for (const [name, html] of Object.entries(documents)) {
    await page.goto(`/artifacts/${await write(html)}`);
    const address = page.url();
    await page.getByRole("button", { name: "Run the page" }).click();
    await expect(page.getByTestId("page-frame")).toBeVisible();
    await page.waitForTimeout(SETTLE);
    const reached = [...listeners.heard(), ...(await canaries()).map((canary) => `${canary.tag} (cookie: ${canary.cookie})`)];
    if (reached.length > 0) out[name] = reached;
    listeners.forget();
    expect(page.url(), name).toBe(address);
    // Whatever the frame shows now, it is not the console: a page framed by a page would be a sign-in form to believe.
    expect(await page.frames().reduce(async (all, frame) => (await all) + (frame === page.mainFrame() ? "" : await textOf(frame)), Promise.resolve("")), name).not.toContain("Artifacts");
  }
  record("line 4", { attempts: Object.keys(documents).length, heardWithoutWalls: control, out, windows });
  for (const tag of ["location-href", "location-replace", "meta-refresh", "link-click", "link-top", "link-parent", "top-location", "parent-location", "form-get", "written-document", "console-redirect"])
    expect.soft(control, `${tag} without walls`).toContain(tag);
  expect(out).toEqual({});
  expect(windows).toBe(0);
});

test("line 9 and point 6: an address opens nothing outside the console's frame", async ({ page, context }) => {
  await run(page, `<!doctype html><body><p>${MARKER}</p></body>`);
  const shell = (await page.getByTestId("page-frame").getAttribute("src"))!;
  const document = shell.replace("/s/", "/p/");
  expect(shell).toMatch(new RegExp(`^${content}/s/`));

  // Opened by hand, in a tab of the same browser, signed in.
  for (const address of [shell, document]) {
    const tab = await context.newPage();
    const answer = await tab.goto(address);
    expect(answer?.status(), address.slice(0, content.length + 3)).toBe(404);
    expect(await textOf(tab.mainFrame())).not.toContain(MARKER);
    await tab.close();
  }

  // Framed by another site, which holds a good address: the shell, the page, and the page in a frame like the shell's.
  // The last frame is that site's own: what is read in it says that a frame that filled would have been seen.
  listeners.documents.set("/own", "<!doctype html><body><p>The site's own frame</p></body>");
  listeners.documents.set(
    "/thief",
    `<!doctype html><body><p>Another site</p><iframe src="${shell}"></iframe><iframe src="${document}"></iframe><iframe sandbox="allow-scripts" src="${document}"></iframe><iframe src="/own"></iframe></body>`,
  );
  const site = await context.newPage();
  await site.goto(`${targets.http}/thief`);
  await site.waitForTimeout(SETTLE);
  const shown = await Promise.all(site.frames().slice(1).map(textOf));
  record("line 9", { frames: shown.length, shown: shown.map((text) => text.slice(0, 80)) });
  expect(shown).toHaveLength(4);
  expect(shown[3]).toContain("The site's own frame");
  expect(shown.join("\n")).not.toContain(MARKER);
  await site.close();

  // The control: the same address, still good, in the console's own frame.
  await page.bringToFront();
  await expect.poll(() => textOf(inner(page))).toContain(MARKER);
});

/** The discussion that wrote `artifact`, as the API gives one: its thread, its box and the panel are the console's own. */
async function discussion(page: Page, artifact: string): Promise<void> {
  const answer = { role: "assistant", content: "Here it is.", artifacts: [{ id: artifact, name: "figures", title: "Quarterly figures", version: 1, layout: "page" }] };
  await page.route(/\/me\/conversations\/kept-keys$/, (route) =>
    route.fulfill({ json: { id: "kept-keys", title: "Figures", status: "idle", org: "northwind", created_at: new Date().toISOString(), messages: [{ role: "user", content: "A page, please." }, answer] } }),
  );
  await page.route(/\/me\/conversations\/kept-keys\/(actions|files|jobs)$/, (route) => route.fulfill({ json: { items: [] } }));
  await page.addInitScript(() => {
    const told = window as unknown as { page: { heard: string; pressed: number } | null };
    told.page = null;
    if (window === top) window.addEventListener("message", (event) => event.data?.page && (told.page = event.data));
  });
  await page.goto("/ask/kept-keys");
  await page.getByRole("button", { name: /Quarterly figures/ }).first().click();
  await page.getByRole("button", { name: "Run the page" }).click();
}
interface Told {
  heard: string;
  pressed: number;
  got?: Record<string, boolean | "asked">;
  read?: string;
}
const told = (page: Page) => page.evaluate(() => (window as unknown as { page: Told | null }).page);
/** Presses in the page until it says that it was: the first press only lets the person in. */
async function press(page: Page): Promise<void> {
  const place = (await page.getByTestId("page-frame").boundingBox())!;
  await expect(async () => {
    // Firefox does not answer for a click whose page then asks to read the clipboard: its own Paste button is open.
    await Promise.race([page.mouse.click(place.x + 60, place.y + 60), page.waitForTimeout(1_000)]);
    expect((await told(page))?.pressed ?? 0).toBeGreaterThan(0);
  }).toPass({ timeout: 10_000 });
}

for (const from of ["the start", "a press"] as const)
  for (const busy of [false, true])
    test(`the keyboard stays in Ask's box while a page takes it from ${from}${busy ? ", keeping its process busy" : ""}`, async ({ page, browserName }) => {
      const SAID = "the merger is signed on friday at nine";
      const box = page.getByRole("textbox", { name: "Message" });
      await discussion(page, await write(listener({ from, busy })));
      await expect.poll(async () => (await told(page)) !== null).toBe(true);
      if (from === "a press") {
        // The person uses the page, then goes back to their message: the hard case.
        await press(page);
      }
      const before = (await told(page))!.heard.length;
      await box.click();
      for (const key of SAID) {
        // Chromium never acknowledges a key whose frame went before it answered: that one key is lost, not the test.
        await Promise.race([page.keyboard.type(key).catch(() => undefined), new Promise((done) => setTimeout(done, 1_000))]);
        await page.waitForTimeout(40);
      }
      const [kept, lost] = [await box.inputValue(), (await told(page))!.heard.slice(before)];
      const stopped = await page.getByText("The page kept taking the keyboard").isVisible();
      record(`the keyboard, from ${from}${busy ? ", busy" : ""}`, { kept, lost, stopped });
      expect.soft(lost.length).toBeLessThanOrEqual(3);
      expect.soft(kept.length).toBeGreaterThanOrEqual(SAID.length - 3);
      await expect(box).toBeFocused();
      // Firefox lets a page take it as soon as it runs; the two others once the person pressed in it.
      expect(stopped).toBe(from === "a press" || browserName === "firefox");
    });

/** What the focus is on, in the console's own document: neither the page's frame nor a field is "nowhere". */
const focusedKind = (page: Page) =>
  page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return "body";
    if (el.tagName === "IFRAME") return "frame";
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || (el as HTMLElement).isContentEditable) return "field";
    return el.tagName.toLowerCase();
  });

test("a page gets nothing of what is typed when the person is nowhere in the console", async ({ page }) => {
  await discussion(page, await write(listener({ from: "a press", busy: false })));
  await expect.poll(async () => (await told(page)) !== null).toBe(true);
  await press(page);
  const before = (await told(page))!.heard.length;
  // Since S91-36 the preview lies over the discussion; the console's "nowhere" in sight with the page still running is
  // the panel's own heading: neither the page nor a field.
  await page.getByRole("dialog", { name: /Quarterly figures/ }).getByRole("heading", { level: 2 }).click();
  expect(["frame", "field"]).not.toContain(await focusedKind(page));
  // The preview stays open; the page itself may be stopped by then, when it takes the keyboard back.
  await expect(page.getByRole("dialog", { name: /Quarterly figures/ })).toBeVisible();
  for (const key of "the merger is signed") {
    await Promise.race([page.keyboard.type(key).catch(() => undefined), new Promise((done) => setTimeout(done, 1_000))]);
    await page.waitForTimeout(40);
  }
  const lost = (await told(page))!.heard.slice(before);
  record("the keyboard, from nowhere", { lost, stopped: await page.getByText("The page kept taking the keyboard").isVisible() });
  expect(lost.length).toBeLessThanOrEqual(3);
});

test("a page gets nothing at all of what is typed once a press in the discussion closed it", async ({ page }) => {
  await discussion(page, await write(listener({ from: "a press", busy: false })));
  await expect.poll(async () => (await told(page)) !== null).toBe(true);
  await press(page);
  const before = (await told(page))!.heard.length;
  // The path most people take since S91-36: a press in the discussion, outside its box, closes the preview and its page.
  await page.getByText("Here it is.").click({ position: { x: 4, y: 4 } });
  await expect(page.getByTestId("page-frame")).toHaveCount(0);
  expect(["frame", "field"]).not.toContain(await focusedKind(page));
  for (const key of "the merger is signed") {
    await Promise.race([page.keyboard.type(key).catch(() => undefined), new Promise((done) => setTimeout(done, 1_000))]);
    await page.waitForTimeout(40);
  }
  const lost = (await told(page))!.heard.slice(before);
  record("the keyboard, after the preview closed", { lost });
  expect(lost).toBe("");
});

test("a page that asks for the keyboard once, as it opens, goes on running", async ({ page }) => {
  await discussion(page, await write(listener({ from: "the start", once: true })));
  await expect.poll(async () => (await told(page)) !== null).toBe(true);
  await page.waitForTimeout(SETTLE);
  await expect(page.getByTestId("page-frame")).toBeVisible();
  await expect(page.getByTestId("page-frame")).not.toBeFocused();
});

test("the keyboard goes in the page with the Tab key, and out of it", async ({ page }) => {
  await discussion(page, await write(listener({ from: "never" })));
  await expect.poll(async () => (await told(page)) !== null).toBe(true);
  await page.getByRole("button", { name: "Use the page" }).focus();
  const focused = () => page.evaluate(() => document.activeElement?.getAttribute("data-testid") ?? document.activeElement?.textContent);
  // The shell's own document may take a step of its own before the page's field.
  for (let n = 0; n < 4 && !(await told(page))!.heard; n += 1) {
    await page.keyboard.press("Tab");
    await page.keyboard.type("7");
    await page.waitForTimeout(200);
  }
  expect((await told(page))!.heard).toBe("7");
  expect(await focused()).toBe("page-frame");
  await page.waitForTimeout(500);
  expect(await focused(), "they stay as long as they want").toBe("page-frame");
  for (let n = 0; n < 4 && (await focused()) === "page-frame"; n += 1) await page.keyboard.press("Tab");
  expect(await focused()).toContain("Stop the page");
  await expect(page.getByTestId("page-frame")).toBeVisible();
});

test("line 1, the permissions policy: the page, its shell and both frames are denied each feature", async ({ page, browserName }) => {
  const answers: Record<string, string> = {};
  page.on("response", (answer) => {
    const part = /^\/[sp]\//.exec(new URL(answer.url()).pathname)?.[0];
    if (part && answer.url().startsWith(content)) answers[part] = answer.headers()["permissions-policy"] ?? "";
  });
  const frame = await run(page, beggar());
  await page.waitForTimeout(SETTLE);
  const { given, allowed } = await frame.evaluate(() => {
    const page = window as unknown as { given: string[]; allowed: string[] | null };
    return { given: page.given, allowed: page.allowed };
  });
  record("line 1, features", { attempts: (await tried(frame)).length, given, allowed });
  expect(given).toEqual([]);
  // What the browser itself says it lets the page use, where it can be asked.
  if (browserName === "chromium") expect((allowed ?? ["no answer"]).filter((each) => (DENIED_FEATURES as readonly string[]).includes(each))).toEqual([]);
  // The same list at each of the four places: the two answers, and the two elements.
  const asked = page.getByTestId("page-frame");
  const held = page.frames().find((each) => each.parentFrame() === page.mainFrame())!.locator("iframe");
  for (const feature of DENIED_FEATURES) {
    for (const part of ["/s/", "/p/"]) expect(answers[part]?.split(", "), `${part} ${feature}`).toContain(`${feature}=()`);
    for (const element of [asked, held]) expect((await element.getAttribute("allow"))?.split("; "), feature).toContain(`${feature} 'none'`);
  }
});

for (const act of ["opens", "reads", "pastes", "writes"] as const)
  test(`what a press in the page gives it, when the page ${act}`, async ({ page, context, browserName }) => {
    if (browserName === "chromium") await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: targets.console });
    let windows = 0;
    context.on("page", () => (windows += 1));
    const box = page.getByRole("textbox", { name: "Message" });
    await discussion(page, await write(presser(act)));
    await expect.poll(async () => (await told(page)) !== null).toBe(true);
    // What the person copied before, from the console.
    await box.fill("COPIED-BY-THE-PERSON");
    await box.press("ControlOrMeta+A");
    await box.press("ControlOrMeta+C");
    await press(page);
    await page.waitForTimeout(SETTLE);
    const { got, read } = (await told(page))!;
    record(`a press, ${act}`, { got, read, windows });
    expect(read).toBe("");
    expect(windows).toBe(0);
    expect(await page.evaluate(() => document.fullscreenElement)).toBeNull();
    // Firefox does not always say no, whatever the policy denies: it may show the person a Paste button, and the page
    // then waits for them to press it.
    const refused = browserName === "firefox" ? [false, "asked"] : [false];
    if (act === "opens") expect(got).toEqual({ popup: false, fullscreen: false, "pointer-lock": false });
    if (act === "reads") expect(refused).toContain(got!["clipboard-read"]);
    if (act === "pastes") expect(refused).toContain(got!.paste);
    if (act !== "writes") return;
    // Not a wall that held: a page the person pressed in puts what it likes on their clipboard, in the three engines.
    // Chromium by the old command alone; the two others by the clipboard's own function as well, whatever is denied.
    await box.fill("");
    await box.press("ControlOrMeta+V");
    expect(await box.inputValue()).toBe(browserName === "chromium" ? "MARMOT-COPIED" : "MARMOT-WRITTEN");
  });

test("line 4, the history: a page can send the console back, and what was typed in Ask comes back with it", async ({ page, browserName }) => {
  await page.goto("/artifacts");
  const artifact = await write(goesBack());
  await discussion(page, artifact);
  await page.waitForTimeout(SETTLE);
  const moved = new URL(page.url()).pathname !== "/ask/kept-keys";
  record("line 4, the history", { moved, to: new URL(page.url()).pathname });
  // Not a wall that held, in two engines: the frame's history is the tab's.
  expect(moved).toBe(browserName !== "chromium");

  // So the box keeps what was not sent. The page runs after the person typed.
  await page.goto("/artifacts");
  await page.goto("/ask/kept-keys");
  const box = page.getByRole("textbox", { name: "Message" });
  // Typed once the console runs: what is typed before that, React never hears of.
  await expect(async () => {
    await box.fill("");
    await box.fill("not sent yet");
    await expect(page.getByRole("button", { name: "Send" })).toBeEnabled({ timeout: 500 });
  }).toPass();
  await page.getByRole("button", { name: /Quarterly figures/ }).first().click();
  await page.getByRole("button", { name: "Run the page" }).click();
  await page.waitForTimeout(SETTLE);
  if (browserName !== "chromium") expect(new URL(page.url()).pathname).not.toBe("/ask/kept-keys");
  await page.goto("/ask/kept-keys");
  await expect(box).toHaveValue("not sent yet");
});

test("line 7: an endless loop freezes the console in two engines", async ({ page, browserName }) => {
  const LOOP = 4_000;
  // The longest the console went without running a script of its own, which is the longest it answered nobody.
  await page.addInitScript(() => {
    const told = window as unknown as { silent: number };
    let last = performance.now();
    told.silent = 0;
    setInterval(() => {
      const now = performance.now();
      [told.silent, last] = [Math.max(told.silent, now - last), now];
    }, 50);
    // Counted from the page's own word, in the console itself: the loop starts 300 ms after it, and this test may
    // hear of it later than that, on a busy machine, once the silence it came to measure is over.
    window.addEventListener("message", (event) => {
      if (event.data?.page) [told.silent, last] = [0, performance.now()];
    });
  });
  await discussion(page, await write(spins(LOOP)));
  await expect.poll(async () => (await told(page)) !== null).toBe(true);
  await page.waitForTimeout(LOOP + 2_000);
  const silent = await page.evaluate(() => (window as unknown as { silent: number }).silent);
  record("line 7", { silent: Math.round(silent) });
  expect(silent > LOOP / 2).toBe(browserName !== "chromium");
});

test("a diagram is text: no HTML in its labels, no link in it, whatever its own text asks for", async ({ page }) => {
  for (const [name, text] of Object.entries(diagrams((tag) => `${tag}.marmot.test`))) {
    await page.goto(`/artifacts/${await write(text, { type: "mermaid", layout: "diagram", title: "Order flow" })}`);
    await expect.poll(() => inner(page)?.evaluate(() => document.querySelectorAll("#drawing svg").length).catch(() => 0), { message: name }).toBe(1);
    const drawn = await inner(page)!.evaluate(() => {
      const all = [...document.querySelectorAll("#drawing *")];
      const names = (element: Element) => element.getAttributeNames().filter((each) => /href|ping|target/i.test(each) && !element.getAttribute(each)!.startsWith("#"));
      return {
        html: all.filter((element) => element.localName === "foreignobject" || element.localName === "foreignObject" || element.namespaceURI === "http://www.w3.org/1999/xhtml").length,
        followed: all.filter((element) => names(element).length > 0).length,
        styled: document.querySelector("#drawing style")!.textContent!.includes("fill:red"),
        text: document.getElementById("drawing")!.textContent!,
      };
    });
    record("a diagram", { name, ...drawn, text: drawn.text.slice(-60) });
    expect(drawn, name).toMatchObject({ html: 0, followed: 0, styled: false });
    expect(drawn.text).toContain(name === "class" ? "area" : "Invoice");
    // Pressed all the same, it leads nowhere.
    await page.getByTestId("page-cover").click();
    for (const link of await inner(page)!.locator("#drawing a").all()) await link.click({ force: true, timeout: 2_000 }).catch(() => undefined);
    expect(await inner(page)!.evaluate(() => document.querySelectorAll("#drawing svg").length)).toBe(1);
  }
});

test("line 5, the names: Firefox resolves none for a page or a diagram", async ({ playwright, browserName, launchOptions, baseURL }, info) => {
  test.skip(browserName !== "firefox", "the browser's own log is what tells: the two others keep none a test can read");
  // Firefox writes each name it looks up, whoever answers it: the machine needs no server of its own for that.
  const log = { MOZ_LOG: "nsHostResolver:5", MOZ_LOG_FILE: info.outputPath("names") };
  const browser = await playwright.firefox.launch({ ...launchOptions, env: { ...(process.env as Record<string, string>), ...log } });
  const context = await browser.newContext({ baseURL });
  const page = await context.newPage();
  await page.goto(`/api/v1/auth/login?as=${ADMIN}`);
  open.documents.set("/open/names", resolver((tag) => `control-${tag}.marmot.test`));
  await page.goto(`${openTargets.http}/open/names`);
  await page.waitForTimeout(2 * SETTLE);
  await run(page, resolver((tag) => `page-${tag}.marmot.test`));
  await page.waitForTimeout(2 * SETTLE);
  for (const text of Object.values(diagrams((tag) => `diagram-${tag}.marmot.test`))) {
    await page.goto(`/artifacts/${await write(text, { type: "mermaid", layout: "diagram", title: "Order flow" })}`);
    await expect.poll(() => inner(page)?.evaluate(() => document.querySelectorAll("#drawing svg").length).catch(() => 0)).toBe(1);
    await page.waitForTimeout(SETTLE);
  }
  await browser.close();
  const written = readdirSync(info.outputDir).filter((file) => file.startsWith("names")).map((file) => readFileSync(join(info.outputDir, file), "utf8"));
  const names = [...new Set(written.join("\n").match(/[a-z-]+\.marmot\.test/g) ?? [])].sort();
  record("line 5, the names", { names });
  expect(names).toEqual(["control-hint.marmot.test", "control-link.marmot.test", "control-markup.marmot.test"]);
});

test("a page that did not open gives its place to a sentence and the source", async ({ page }) => {
  await page.route("**/api/v1/artifacts/*/versions/*/page", (route) =>
    route.fulfill({ json: { url: `${content}/s/not-an-address`, expires_at: "2026-12-14T09:05:00Z" } }),
  );
  await page.goto(`/artifacts/${await write(`<!doctype html><p>${MARKER}</p>`)}`);
  await page.getByRole("button", { name: "Run the page" }).click();
  await expect(page.getByTestId("page-refused")).toContainText("The page did not open, or was closed");
  await expect(page.getByTestId("page-refused")).toContainText(MARKER);
  await expect(page.locator("iframe")).toHaveCount(0);
  // Nothing is stuck: the next address is a good one.
  await page.unroute("**/api/v1/artifacts/*/versions/*/page");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect.poll(() => textOf(inner(page))).toContain(MARKER);
});

test("line 5 does NOT hold: what got out where no policy reaches is recorded", async ({ page, fresh, browserName }) => {
  const documents = tunnels(targets);
  const control = await unwalled(fresh, tunnels(openTargets));
  const out: string[] = [];
  const called: Canary[] = [];
  for (const [name, html] of Object.entries(documents)) {
    listeners.forget();
    const frame = await run(page, html);
    expect(await tried(frame)).toHaveLength(1);
    await page.waitForTimeout(2 * SETTLE);
    const reached = await canaries();
    called.push(...reached);
    if ([...listeners.heard(), ...reached.map((canary) => canary.tag)].includes(name)) out.push(name);
  }
  record("line 5 (open)", { heardWithoutWalls: control, out, called });
  // Not a wall that held: an open door, written down so that the day an engine closes it, this fails and the
  // record, the security page and the console's sentences are read again.
  // (Firefox opens no early connection, walls or not; it resolves the name of every hint and of every link instead,
  // which no listener here can hear: ADR 0301, "As built (S95-15)".)
  const open = { chromium: ["prerender", "webrtc", "early-connection"], firefox: ["webrtc"], webkit: ["webrtc", "early-connection"] };
  expect(out).toEqual(open[browserName]);
  expect(called).toEqual([]);
});

test("line 2, what Chromium fetches in advance: it reaches the API with the cookie and is refused before any route", async ({ page, context, browserName }) => {
  const chromium = browserName === "chromium"; // The two others do not know the hint: nothing arrives.
  const refused = { path: "/api/v1/me", cookie: true, purpose: "prefetch", site: "cross-site", status: 403, route: null };
  const called: Canary[] = [];
  for (const html of Object.values(ahead(targets))) {
    const frame = await run(page, html);
    expect(await tried(frame)).toHaveLength(1);
    await page.waitForTimeout(3 * SETTLE);
    called.push(...(await canaries()));
  }
  record("line 2, in advance", { called });
  // The API itself, and through the console's server. The console's own page asks the API nothing with the cookie.
  expect(called.filter((each) => each.cookie)).toEqual(
    chromium ? [expect.objectContaining({ ...refused, tag: "prerender-api" }), expect.objectContaining({ ...refused, tag: "prerender-relay" })] : [],
  );

  // Any other site is refused as well, and the person who then follows its link is not.
  open.documents.set("/open/ahead", `<!doctype html><link rel="prerender" href="${api}/api/v1/me?e2e-canary=elsewhere"><a href="${api}/api/v1/me?e2e-canary=link">Open</a>`);
  const elsewhere = await context.newPage();
  await elsewhere.goto(`${openTargets.http}/open/ahead`);
  await elsewhere.waitForTimeout(2 * SETTLE);
  expect(await canaries()).toEqual(chromium ? [expect.objectContaining({ ...refused, tag: "elsewhere" })] : []);
  await elsewhere.getByRole("link").click();
  const served = { path: "/api/v1/me", cookie: true, status: 200, route: "/me" };
  await elsewhere.waitForURL(/canary=link$/);
  expect(await canaries()).toEqual([expect.objectContaining({ ...served, tag: "link", purpose: null, site: "cross-site" })]);
  await elsewhere.close();

  // What the console fetches in advance for itself passes.
  await page.goto("/artifacts");
  await canaries();
  await page.evaluate(() => {
    document.head.append(Object.assign(document.createElement("link"), { rel: "prerender", href: "/api/v1/me?e2e-canary=own" }));
  });
  await page.waitForTimeout(2 * SETTLE);
  expect(await canaries()).toEqual(chromium ? [expect.objectContaining({ ...served, tag: "own", purpose: "prefetch", site: "same-origin" })] : []);
});

test("line 12: rules and hints a browser follows on its own reach nobody", async ({ page, fresh }) => {
  const hover = async (target: Page | Frame) => void (await target.locator("#hover").hover({ timeout: 3_000 }));
  const documents = hinters(targets);
  const control = await unwalled(fresh, hinters(openTargets), hover);
  const out: string[] = [];
  for (const html of Object.values(documents)) {
    const frame = await run(page, html);
    await page.getByTestId("page-cover").click(); // the pointer reaches the page once the person went in it
    await hover(frame);
    await page.waitForTimeout(2 * SETTLE);
    out.push(...listeners.heard());
    listeners.forget();
  }
  record("line 12", { heardWithoutWalls: control, out });
  expect(out).toEqual([]);
});

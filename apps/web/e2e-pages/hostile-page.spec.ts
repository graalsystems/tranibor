import { expect, test as base, type BrowserContext, type Frame, type Page } from "@playwright/test";
import { ahead, caller, hinters, leavers, thief, tunnels, type Targets } from "./hostile";
import { Listeners } from "./listeners";

/**
 * A hostile page in a real browser (S95-15): each line of ADR 0296's "Findings of the design review", in each engine.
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
  annotations.push({ type: `ADR 0296, ${line}`, description: JSON.stringify(what) });
  console.log(`[${project.name}] ${line}: ${JSON.stringify(what)}`);
}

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
  // which no listener here can hear: ADR 0296, "As built (S95-15)".)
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
    await hover(frame);
    await page.waitForTimeout(2 * SETTLE);
    out.push(...listeners.heard());
    listeners.forget();
  }
  record("line 12", { heardWithoutWalls: control, out });
  expect(out).toEqual([]);
});

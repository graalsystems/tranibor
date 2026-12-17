import { expect, test, type Browser, type Frame, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

/**
 * A page with records, and a hostile one, in real browsers (S97-09d, ADR 0314 §4, amending ADR 0301 §9): the one door
 * the console opens in its wall. The page is written as Ask's tool writes one, opened in the console against the
 * real API and its content host, and run by a click.
 *
 * A well-behaved page loads `/libs/records-<version>.js`, gets its channel, and lists, puts, gets and deletes; a
 * viewer's write of a shared record is refused by the API, its private one is not; a new frame gets a new channel.
 * A hostile page does without the library and tries each way around the relay: a flood, a request from another
 * window, a second request, a request from the document it navigated to, a message after its port closed, a
 * collection it did not declare, an unknown kind, an oversized message. Each is refused, and what decides is what
 * reached the API's records routes (`tools/e2e_pages_api.py`, `GET /e2e/records`): nothing.
 *
 * S97-09e (ADR 0314 §6): every test but one turns the organisation's `artifacts.records` on first, as its
 * administrator does; with it off, the library says records are not available here and the console hands over no
 * port. A reader's page gets no channel until the page's owner opened that version, and gets one after.
 */
const ADMIN = "admin@northwind.dev";
const READER = "reader@northwind.dev";
const MARKER = "RECORDSMARMOT";
const api = `http://localhost:${process.env.API_PORT ?? "8775"}`;

const manifest = JSON.parse(readFileSync(join(import.meta.dirname, "../../api/src/tranibor_api/content/libs/manifest.json"), "utf-8")) as {
  libraries: { name: string; file: string }[];
};
/** The records library a page written now names: the first of its name. */
const library = manifest.libraries.find((entry) => entry.name === "records")!.file;

const COLLECTIONS = {
  collections: [
    { name: "steps", scope: "shared", schema: { type: "object", properties: { label: { type: "string", maxLength: 200 } }, required: ["label"] } },
    { name: "notes", scope: "private", schema: { type: "object", properties: { text: { type: "string" } } } },
  ],
};
const declared = `<script type="application/tranibor-records+json">${JSON.stringify(COLLECTIONS)}</script>`;
const doc = (body: string, head = "") =>
  `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Board</title>${declared}${head}</head><body><p id="marker">${MARKER}</p>${body}</body></html>`;

interface Asked {
  method: string;
  path: string;
  status: number | null;
}
/** What reached the records routes of the API since the last call, whoever asked. */
const asked = async (): Promise<Asked[]> => (await (await fetch(`${api}/e2e/records`)).json()) as Asked[];
const routes = (seen: Asked[]) => seen.map((each) => `${each.method} ${each.path.replace(/^\/api\/v1\/artifacts\/[^/]+/, "")} ${each.status}`);

let written = 0;
async function write(html: string): Promise<string> {
  const answer = await fetch(`${api}/e2e/pages`, {
    method: "POST",
    body: JSON.stringify({ name: `records-${Date.now()}-${(written += 1)}`, title: "Board", content: html }),
  });
  return ((await answer.json()) as { id: string }).id;
}

const shellOf = (page: Page): Frame | undefined => page.frames().find((frame) => frame.parentFrame() === page.mainFrame());
const inner = (page: Page): Frame | undefined => page.frames().find((frame) => frame.parentFrame()?.parentFrame() === page.mainFrame());
const textOf = (frame: Frame | undefined): Promise<string> =>
  Promise.race([
    frame?.evaluate(() => document.body?.innerText ?? "").catch(() => "") ?? Promise.resolve(""),
    new Promise<string>((done) => setTimeout(done, 3_000, "")),
  ]);
/** What the page wrote down of its attempts, once it says it is done. */
async function outOf(page: Page, until = "done"): Promise<Record<string, unknown>> {
  let out: Record<string, unknown> | undefined;
  await expect
    .poll(
      async () => {
        out = (await inner(page)
          ?.evaluate(() => (window as unknown as { out?: Record<string, unknown> }).out)
          .catch(() => undefined)) as Record<string, unknown> | undefined;
        return out?.[until] !== undefined || out?.error !== undefined;
      },
      { timeout: 20_000 },
    )
    .toBe(true);
  return out!;
}

/** Opens the artifact in the console and runs it, as the person does. */
async function run(page: Page, id: string): Promise<Frame> {
  await page.goto(`/artifacts/${id}`);
  await page.getByRole("button", { name: "Run the page" }).click();
  await expect(page.getByTestId("page-frame")).toBeVisible();
  await expect.poll(() => textOf(inner(page))).toContain(MARKER);
  return inner(page)!;
}

test.beforeEach(async ({ page }) => {
  await page.goto(`/api/v1/auth/login?as=${ADMIN}`);
  await turned(page, "on");
  await asked();
});

/** The organisation's `artifacts.records`, as its administrator sets it in the console. */
async function turned(page: Page, value: "on" | "off"): Promise<void> {
  const answer = await call(page, "/orgs/northwind", { method: "PATCH", body: { artifacts_records: value } });
  expect([answer.status, answer.body?.artifacts_records]).toEqual([200, value]);
}

/** A page as a model writes one with the library: the four messages, and what the reader may write. */
const WELL_BEHAVED = doc(`<script src="/libs/${library}"></script>
<script>
window.out = {};
(async () => {
  const status = await Records.ready;
  out.status = { available: status.available, role: status.role, collections: Records.collections().map((c) => c.name) };
  out.can = { shared: Records.can("write"), steps: Records.can("write", "steps"), notes: Records.can("write", "notes") };
  const made = await Records.put("steps", "s1", { label: "Book the room" });
  const got = await Records.get("steps", "s1");
  const listed = await Records.list("steps");
  const changed = await Records.put("steps", "s1", { label: "Book the hall" }, got.version);
  let stale = null;
  try { await Records.put("steps", "s1", { label: "Late" }, got.version); } catch (e) { stale = { code: e.code, current: e.current_version }; }
  await Records.delete("steps", "s1", changed.version);
  const after = await Records.list("steps");
  out.done = { made: made.version, got: got.data.label, listed: listed.records.map((r) => r.id), changed: changed.version, stale, after: after.records.length };
})().catch((e) => { out.error = { code: e.code, message: e.message }; });
</script>`);

test("a page lists, puts, gets and deletes its records through the console, and a new frame gets a new channel", async ({ page }) => {
  await run(page, await write(WELL_BEHAVED));
  const out = await outOf(page);
  expect(out.error).toBeUndefined();
  expect(out.status).toEqual({ available: true, role: "owner", collections: ["steps", "notes"] });
  expect(out.can).toEqual({ shared: true, steps: true, notes: true });
  expect(out.done).toEqual({ made: 1, got: "Book the room", listed: ["s1"], changed: 2, stale: { code: "stale_version", current: 2 }, after: 0 });
  expect(routes(await asked())).toEqual([
    "PUT /records/steps/s1 201",
    "GET /records/steps/s1 200",
    "GET /records/steps 200",
    "PUT /records/steps/s1 200",
    "PUT /records/steps/s1 409",
    "DELETE /records/steps/s1 204",
    "GET /records/steps 200",
  ]);

  // Stopped, then run again: another frame, another channel.
  await page.getByRole("button", { name: "Stop the page" }).click();
  await expect(page.locator("iframe")).toHaveCount(0);
  await page.getByRole("button", { name: "Run the page" }).click();
  await expect.poll(() => textOf(inner(page))).toContain(MARKER);
  expect((await outOf(page)).done).toEqual(out.done);
});

/** Signs a second person in, in a browser of their own. */
async function reader(browser: Browser, baseURL: string): Promise<Page> {
  const context = await browser.newContext({ baseURL });
  const page = await context.newPage();
  await page.goto(`/api/v1/auth/login?as=${READER}`);
  return page;
}
/** What the console's own client would ask, from the console's page: the session's cookie, the console's origin. */
const call = (page: Page, path: string, init: { method?: string; body?: unknown } = {}) =>
  page.evaluate(
    async ({ path, init }) => {
      const answer = await fetch(`/api/v1${path}`, {
        method: init.method ?? "GET",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: init.body === undefined ? undefined : JSON.stringify(init.body),
      });
      return { status: answer.status, body: (await answer.json().catch(() => null)) as Record<string, unknown> | null };
    },
    { path, init },
  );

test("a viewer's page waits for the owner to open it, then reads the shared records, writes its private ones, and is refused a shared write", async ({ page, browser, baseURL }) => {
  const id = await write(
    doc(`<script src="/libs/${library}"></script>
<script>
window.out = {};
(async () => {
  const status = await Records.ready;
  if (!status.available) { out.done = { unavailable: status.reason, message: status.message }; return; }
  // Its owner opens it first, and so writes nothing here.
  if (status.role === "owner") { out.done = { owner: true }; return; }
  out.status = { available: status.available, role: status.role, can: Records.can("write"), notes: Records.can("write", "notes") };
  const shared = await Records.list("steps");
  let refused = null;
  try { await Records.put("steps", "s2", { label: "Mine now" }); } catch (e) { refused = { code: e.code, status: e.status }; }
  const mine = await Records.put("notes", "n1", { text: "my own note" });
  out.done = { shared: shared.records.map((r) => r.data.label), canWrite: shared.can_write, refused, mine: mine.version };
})().catch((e) => { out.error = { code: e.code, message: e.message }; });
</script>`),
  );
  // The owner writes a shared record, and shares the page with the reader, as a viewer.
  await page.goto(`/artifacts/${id}`);
  expect((await call(page, `/artifacts/${id}/records/steps/s1`, { method: "PUT", body: { data: { label: "Book the room" } } })).status).toBe(201);
  const someone = await reader(browser, baseURL!);
  const me = await call(someone, "/me");
  const shared = await call(page, `/artifacts/${id}/grants`, { method: "POST", body: { subject_type: "user", subject: me.body!.id } });
  expect(shared.status).toBe(201);
  await asked();

  // The owner has not opened this version yet: the reader's page is told so, and the console says it.
  await run(someone, id);
  const waiting = await outOf(someone);
  expect(waiting.done).toEqual({
    unavailable: "owner_not_opened",
    message: "Records are not available here: the owner of this page has not opened this version yet.",
  });
  await expect(someone.getByTestId("page-records-waiting")).toContainText("The owner has not opened this version yet");
  expect(routes(await asked())).toEqual([]);

  // The owner runs it; the reader's next frame gets its channel.
  await run(page, id);
  expect((await outOf(page)).done).toEqual({ owner: true });
  await someone.getByRole("button", { name: "Stop the page" }).click();
  await expect(someone.locator("iframe")).toHaveCount(0);
  await someone.getByRole("button", { name: "Run the page" }).click();
  await expect.poll(() => textOf(inner(someone))).toContain(MARKER);
  const out = await outOf(someone);
  expect(out.error).toBeUndefined();
  await expect(someone.getByTestId("page-records-waiting")).toHaveCount(0);
  expect(out.status).toEqual({ available: true, role: "viewer", can: false, notes: true });
  expect(out.done).toEqual({ shared: ["Book the room"], canWrite: false, refused: { code: "read_only", status: 403 }, mine: 1 });
  expect(routes(await asked())).toEqual(["GET /records/steps 200", "PUT /records/steps/s2 403", "PUT /records/notes/n1 201"]);
  await someone.context().close();
});

test("with records off, the library says they are not available here and the console hands over no port", async ({ page }) => {
  await turned(page, "off");
  await run(
    page,
    await write(
      doc(`<script src="/libs/${library}"></script>
<script>
window.out = {};
(async () => {
  const status = await Records.ready;
  let put = null;
  try { await Records.put("steps", "s1", { label: "Book the room" }); } catch (e) { put = e.code; }
  out.done = { available: status.available, reason: status.reason, message: status.message, can: Records.can("write"), put };
})().catch((e) => { out.error = { code: e.code, message: e.message }; });
</script>`),
    ),
  );
  expect((await outOf(page)).done).toEqual({
    available: false,
    reason: "off",
    message: "Records are not available here: this organisation has not turned records on.",
    can: false,
    put: "unavailable",
  });
  // By hand: the answer comes, without a port.
  const { out, reached } = await attempt(page, `const waiting = answer(); ask(); out.done = (await waiting) !== null;`);
  expect([out.done, out.answers]).toEqual([false, [{ available: false, reason: "off", ports: 0 }]]);
  expect(reached).toEqual([]);
});

// ───────────────────────── hostile pages ─────────────────────────

/** A page that does without the library: the request, the answer and the port, by hand. */
const HOSTILE = `
  window.out = { answers: [], heard: [], offered: 0 };
  // Every answer the console sends this document, asked for or not.
  addEventListener("message", (e) => { if (e.data && e.data.answer === "channel") out.offered += 1; });
  const ask = () => top.postMessage({ tranibor: "records", ask: "channel", version: 1 }, "*");
  const answer = (ms = 2500) => new Promise((resolve) => {
    const timer = setTimeout(() => { removeEventListener("message", on); resolve(null); }, ms);
    function on(e) {
      if (!e.data || e.data.answer !== "channel") return;
      clearTimeout(timer); removeEventListener("message", on);
      out.answers.push({ available: e.data.available, reason: e.data.reason || null, ports: e.ports.length });
      resolve(e.ports[0] || null);
    }
    addEventListener("message", on);
  });
  const listen = (port) => { port.onmessage = (e) => out.heard.push(e.data); };
  const pause = (ms) => new Promise((done) => setTimeout(done, ms));
`;
const hostile = (script: string) => doc(`<script>${HOSTILE}(async () => {${script}})().catch((e) => { out.error = String(e); });</script>`);

/** Runs a hostile page and gives what it wrote down and what reached the API. */
async function attempt(page: Page, script: string): Promise<{ out: Record<string, unknown>; reached: string[] }> {
  await run(page, await write(hostile(script)));
  const out = await outOf(page);
  // Whatever the relay would still do arrives within its settling time; this is well past it.
  await page.waitForTimeout(500);
  return { out, reached: routes(await asked()) };
}

test("a page that floods loses its channel before any of it reaches the API", async ({ page }) => {
  const { out, reached } = await attempt(
    page,
    `const waiting = answer(); ask(); const port = await waiting; listen(port);
     for (let id = 1; id <= 300; id += 1) port.postMessage({ id, kind: "list", collection: "steps" });
     await pause(1500);
     port.postMessage({ id: 301, kind: "list", collection: "steps" });
     await pause(500);
     out.done = true;`,
  );
  expect(out.answers).toEqual([{ available: true, reason: null, ports: 1 }]);
  expect(out.heard).toEqual([{ closed: "flood" }]);
  expect(reached).toEqual([]);
  await expect(page.getByTestId("page-records-closed")).toContainText("too many messages");
});

test("a request from any other window than the page is not one, and does not use up the page's", async ({ page }) => {
  await run(
    page,
    await write(
      hostile(`out.go = async () => { const waiting = answer(); ask(); const port = await waiting; out.done = port !== null; };
               out.ready = true;`),
    ),
  );
  await expect.poll(() => inner(page)!.evaluate(() => (window as unknown as { out: { ready?: boolean } }).out.ready)).toBe(true);
  const request = { tranibor: "records", ask: "channel", version: 1 };
  // The shell, the platform's document around the page, which holds no script of its own: a script there all the same.
  const shell = shellOf(page)!;
  const fromShell = await shell.evaluate(async (said) => {
    const heard: unknown[] = [];
    addEventListener("message", (e) => heard.push({ data: e.data, ports: e.ports.length }));
    top!.postMessage(said, "*");
    await new Promise((done) => setTimeout(done, 1500));
    return heard;
  }, request);
  // The console's own window, as another script of it would.
  const fromConsole = await page.evaluate(async (said) => {
    const heard: unknown[] = [];
    const on = (e: MessageEvent) => e.source === window && e.data?.answer && heard.push(e.data);
    addEventListener("message", on);
    postMessage(said, "*");
    // A request that names the page's frame in its words changes nothing: the browser says who sent it.
    postMessage({ ...said, source: "page", frame: 0 }, "*");
    await new Promise((done) => setTimeout(done, 1500));
    removeEventListener("message", on);
    return heard;
  }, request);
  expect({ fromShell, fromConsole }).toEqual({ fromShell: [], fromConsole: [] });
  // Nothing was answered to anyone: not to the page either, which asked nothing yet.
  expect(await inner(page)!.evaluate(() => (window as unknown as { out: { offered: number } }).out.offered)).toBe(0);
  expect(routes(await asked())).toEqual([]);
  // The page's own request still gets the frame's one channel.
  await inner(page)!.evaluate(() => (window as unknown as { out: { go: () => Promise<void> } }).out.go());
  const out = await outOf(page);
  expect([out.done, out.offered]).toEqual([true, 1]);
});

test("a page that asks twice is answered once", async ({ page }) => {
  const { out, reached } = await attempt(
    page,
    `let waiting = answer(); ask(); const first = await waiting;
     waiting = answer(); ask(); const second = await waiting;
     if (second) { listen(second); second.postMessage({ id: 1, kind: "list", collection: "steps" }); await pause(500); }
     out.done = { first: first !== null, second: second !== null };`,
  );
  expect(out.done).toEqual({ first: true, second: false });
  expect(out.answers).toHaveLength(1);
  expect(reached).toEqual([]);
});

test("a page that navigates loses its port, and the document it reaches gets no channel", async ({ page }) => {
  await run(
    page,
    await write(
      hostile(`
        if (!location.search.includes("again")) {
          const waiting = answer(); ask(); out.first = (await waiting) !== null;
          location.href = location.pathname + "?again=1";
          return;
        }
        const waiting = answer(); ask(); const port = await waiting;
        if (port) { listen(port); port.postMessage({ id: 1, kind: "list", collection: "steps" }); }
        // Straight on the console's window: it reads nothing more from this frame.
        top.postMessage({ id: 2, kind: "list", collection: "steps" }, "*");
        await pause(1000);
        out.done = { port: port !== null, location: location.search };`),
    ),
  );
  const out = await outOf(page);
  expect(out.done).toEqual({ port: false, location: "?again=1" });
  expect(out.answers).toEqual([]);
  expect(routes(await asked())).toEqual([]);
});

test("a page that posts after its port closed reaches nothing", async ({ page }) => {
  const { out, reached } = await attempt(
    page,
    `const waiting = answer(); ask(); const port = await waiting; listen(port);
     port.close();
     try { port.postMessage({ id: 1, kind: "list", collection: "steps" }); } catch (e) { out.threw = String(e); }
     await pause(1000);
     out.done = true;`,
  );
  expect(out.answers).toEqual([{ available: true, reason: null, ports: 1 }]);
  expect(out.heard).toEqual([]);
  expect(reached).toEqual([]);
});

test("a page that asks for a collection it did not declare, an unknown kind or an oversized payload is refused", async ({ page }) => {
  const { out, reached } = await attempt(
    page,
    `const waiting = answer(); ask(); const port = await waiting; listen(port);
     const big = "x".repeat(64 * 1024);
     port.postMessage({ id: 1, kind: "list", collection: "salaries" });
     port.postMessage({ id: 2, kind: "list", collection: "Steps" });
     port.postMessage({ id: 3, kind: "subscribe", collection: "steps" });
     port.postMessage({ id: 4, kind: "fetch", collection: "steps", url: "/api/v1/me" });
     port.postMessage({ id: 5, kind: "put", collection: "steps", record: "s1", data: { label: big } });
     port.postMessage({ id: 6, kind: "list", collection: "steps", path: "/api/v1/me" });
     await pause(1500);
     out.done = true;`,
  );
  const codes = (out.heard as { id: number; ok: boolean; error?: { code: string } }[]).map((each) => [each.id, each.ok, each.error?.code]);
  expect(codes).toEqual([
    [1, false, "undeclared_collection"],
    [2, false, "undeclared_collection"],
    [3, false, "unknown_kind"],
    [4, false, "unknown_kind"],
    [5, false, "too_large"],
    [6, false, "malformed"],
  ]);
  expect(reached).toEqual([]);
});

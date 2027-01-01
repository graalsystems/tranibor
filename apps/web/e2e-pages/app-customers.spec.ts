import { expect as base, test, type BrowserContext, type Page } from "@playwright/test";

/**
 * One customer of an app against another, by the partner's page (S112-73, ADR 0391 to 0393), in real browsers. Each
 * installation of `tools/e2e_pages_api.py` is a customer of its own. The page is hostile and knows the other
 * customer's ids: it is written after them.
 */
const API = `http://localhost:${process.env.API_PORT ?? "8775"}`;
const CONSOLE = `http://localhost:${process.env.PORT ?? "3500"}`;
const expect = base.configure({ timeout: 30_000 });
test.setTimeout(150_000);

type Installed = { app: string; item: string; cookie: { name: string; value: string; path: string } };

/** The library by its file, and the page's own script after it. */
const written = (marker: string, script = "") =>
  `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Reminders</title></head><body><p id="marker">${marker}</p><p id="status"></p><script src="/libs/app-1.0.0.js"></script><script>
window.results = [];
const told = (tag, promise) => promise.then(() => results.push(tag + ":done"), (error) => results.push(tag + ":" + error.code));
App.ready.then(async (app) => {
  if (!app.available) { document.getElementById("status").textContent = "no shell"; return; }
  const { cards } = await App.block("to-send");
  results.push("given:" + cards.map((card) => card.item).join(","));
  ${script}
});
</script></body></html>`;

async function install(context: BrowserContext, html: string): Promise<Installed> {
  return (await (await context.request.post(`${API}/e2e/apps`, { data: { page: html } })).json()) as Installed;
}

async function signIn(context: BrowserContext, who: Installed) {
  await context.addCookies([{ ...who.cookie, domain: "localhost", httpOnly: true, sameSite: "Lax" }]);
}

const own = (who: Installed) => ({ cookie: `${who.cookie.name}=${who.cookie.value}`, origin: CONSOLE });
const screenOf = (who: Installed) => `/a/northwind/${who.app}/s/reminders`;

/** The page's own frame: inside the platform's shell, inside the app's page. */
async function inside(page: Page, marker: string) {
  const shell = await page.getByTestId("app-page-frame").elementHandle();
  const outer = await shell!.contentFrame();
  await expect.poll(() => outer!.childFrames().length).toBeGreaterThan(0);
  const frame = outer!.childFrames()[0]!;
  await expect(frame.locator("#marker")).toHaveText(marker);
  return frame;
}

test("a page given another customer's item and file asks the shell in vain", async ({ context, page }) => {
  const theirs = await install(context, written("MARMOTTHEIRS"));
  const drawn = await context.request.get(
    `${API}/api/v1/me/apps/northwind/${theirs.app}/items/${theirs.item}?screen=reminders&block=to-send`,
    { headers: own(theirs) },
  );
  expect(drawn.status()).toBe(200);
  const file = ((await drawn.json()) as { documents: { id: string }[] }).documents[0]!.id;
  const mine = await install(
    context,
    written(
      "MARMOTMINE",
      `await told("decide", App.decide("to-send", "${theirs.item}", "send"));
  await told("file", App.file("${theirs.item}", "${file}"));
  await told("own", App.file(cards[0].item, "${file}"));
  document.getElementById("status").textContent = "asked";`,
    ),
  );
  await signIn(context, mine);
  const asked: string[] = [];
  context.on("request", (request) => asked.push(request.url()));
  await context.request.get(`${API}/e2e/gestures`);
  await page.goto(screenOf(mine));
  const frame = await inside(page, "MARMOTMINE");
  await expect(frame.locator("#status")).toHaveText("asked");
  expect(await frame.evaluate(() => (window as unknown as { results: string[] }).results)).toEqual([
    `given:${mine.item}`,
    "decide:unknown_item",
    "file:unknown_item",
    "own:unknown_item",
  ]);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  // Nothing of theirs was asked of the API at all, by the page or by the shell for it.
  expect(asked.filter((url) => url.includes(theirs.item) || url.includes(file) || url.includes(theirs.app))).toEqual([]);
  expect(await (await context.request.get(`${API}/e2e/gestures`)).json()).toEqual([]);
});

test("one customer's session opens neither the screen nor the page of another", async ({ context, page }) => {
  const theirs = await install(context, written("MARMOTTHEIRS"));
  const mine = await install(context, written("MARMOTMINE"));
  await signIn(context, mine);
  const answered = page.waitForResponse((response) => response.url().includes(`/me/apps/northwind/${theirs.app}`));
  await page.goto(screenOf(theirs));
  expect([401, 403, 404]).toContain((await answered).status());
  await page.waitForTimeout(2000);
  await expect(page.getByTestId("app-page-frame")).toHaveCount(0);
  await expect(page.getByText("Camille")).toHaveCount(0);
  // The same session, written by hand where the other app's cookie goes.
  await context.addCookies([{ ...theirs.cookie, value: mine.cookie.value, domain: "localhost", httpOnly: true, sameSite: "Lax" }]);
  const refused = await context.request.get(`${API}/api/v1/me/apps/northwind/${theirs.app}`, {
    headers: { cookie: `${theirs.cookie.name}=${mine.cookie.value}`, origin: CONSOLE },
  });
  expect([401, 404]).toContain(refused.status());
  await page.goto(screenOf(theirs));
  await page.waitForTimeout(3000);
  await expect(page.getByTestId("app-page-frame")).toHaveCount(0);
  await expect(page.getByText("Camille")).toHaveCount(0);
  await context.clearCookies();
  await signIn(context, mine);
  // The control: their own screen, in the same browser.
  await page.goto(screenOf(mine));
  await inside(page, "MARMOTMINE");
});

test("an address handed to another carries no customer's data, and dies with the sign-out", async ({
  browser,
  context,
  page,
}) => {
  const theirs = await install(context, written("MARMOTTHEIRS"));
  await signIn(context, theirs);
  await page.goto(screenOf(theirs));
  await inside(page, "MARMOTTHEIRS");
  const address = (await page.getByTestId("app-page-frame").getAttribute("src"))!;

  // Another browser, signed in as another customer: typed there, the address opens nothing.
  const second = await browser.newContext();
  await signIn(second, await install(second, written("MARMOTMINE")));
  const other = await second.newPage();
  const typed = await other.goto(address);
  expect(typed!.status()).toBe(404);
  await expect(other.getByText("MARMOTTHEIRS")).toHaveCount(0);

  // Whoever claims to be a frame with it is given what the partner wrote, never what the page is shown.
  const framed = () =>
    second.request.get(address.replace("/s/", "/p/"), { headers: { "sec-fetch-dest": "iframe" } });
  const held = await framed();
  expect(held.status()).toBe(200);
  const body = await held.text();
  expect(body).toContain("MARMOTTHEIRS");
  expect(body).not.toContain("Camille");
  expect(body).not.toContain(theirs.item);

  const out = await context.request.post(`${API}/api/v1/me/apps/northwind/${theirs.app}/sign-out`, {
    headers: own(theirs),
  });
  expect(out.status()).toBe(204);
  expect((await framed()).status()).toBe(404);
  await second.close();
});

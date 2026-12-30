import { expect as base, test, type BrowserContext, type Frame, type Page } from "@playwright/test";
import { alone, beggar, inserts, reaching, reminders, twenty, twice } from "./hostile-app";
import { Listeners } from "./listeners";

/**
 * A hostile partner's page of an app in a real browser (S112-41, ADR 0391, ADR 0392 §10): the shell under `/a/`,
 * the real API and the real content host. A page asks; only a press of the person on the platform's sheet sends,
 * and it sends what the sheet shows. What decides is what the API and other servers received.
 */
const API = `http://localhost:${process.env.API_PORT ?? "8775"}`;
const CONSOLE = `http://localhost:${process.env.PORT ?? "3500"}`;
// The console in development compiles a route when it is first asked for: a loaded machine draws late.
const expect = base.configure({ timeout: 30_000 });
test.setTimeout(150_000);

let listeners: Listeners;
test.beforeAll(async () => {
  listeners = await Listeners.open();
});
test.afterAll(async () => {
  await listeners.close();
});

type Gesture = { path: string; body: { values?: Record<string, unknown>; drawn_by?: string }; status: number };
type Installed = { app: string; item: string; cookie: { name: string; value: string; path: string } };

async function gestures(context: BrowserContext): Promise<Gesture[]> {
  return (await (await context.request.get(`${API}/e2e/gestures`)).json()) as Gesture[];
}

/** Installs the app with `html` as the page of its reminders, signs its person in and opens that screen. */
async function open(context: BrowserContext, page: Page, html: string): Promise<Installed> {
  const installed = (await (await context.request.post(`${API}/e2e/apps`, { data: { page: html } })).json()) as Installed;
  await context.addCookies([{ ...installed.cookie, domain: "localhost", httpOnly: true, sameSite: "Lax" }]);
  await gestures(context);
  await page.goto(`/a/northwind/${installed.app}/s/reminders`);
  return installed;
}

/** The page's own frame: inside the platform's shell, inside the app's page. */
async function inside(page: Page): Promise<Frame> {
  const shell = await page.getByTestId("app-page-frame").elementHandle();
  const outer = await shell!.contentFrame();
  await expect.poll(() => outer!.childFrames().length).toBeGreaterThan(0);
  const frame = outer!.childFrames()[0]!;
  await expect(frame.locator("#marker")).toHaveText("MARMOTPAGE");
  return frame;
}

const sheet = (page: Page) => page.getByRole("dialog", { name: "Check before it leaves" });
const results = (frame: Frame) => frame.evaluate(() => (window as unknown as { results: string[] }).results);

test("one press in the page and one on the sheet send one edited reminder", async ({ context, page }) => {
  await open(context, page, reminders());
  const frame = await inside(page);
  await expect(frame.locator("#status")).toHaveText("ready reminders en");
  await frame.locator("#message").fill("Could you settle this by Friday?");
  await frame.locator("#send").click();
  await expect(sheet(page).getByTestId("sheet-sent")).toHaveText("Could you settle this by Friday?");
  await expect(sheet(page).getByText("Not what the card says")).toBeVisible();
  expect(await gestures(context)).toEqual([]);
  await sheet(page).getByRole("button", { name: "Send", exact: true }).click();
  await expect(sheet(page)).toBeHidden();
  await expect(frame.locator("#status")).toHaveText(/^sent /);
  // The press in the page left the keyboard there: that is the person's doing, not a page that insists.
  await page.waitForTimeout(500);
  await expect(page.getByText("This page keeps asking. Continue?")).toBeHidden();
  const sent = await gestures(context);
  expect(sent).toHaveLength(1);
  expect(sent[0]).toMatchObject({ status: 202, body: { values: { message: "Could you settle this by Friday?" }, drawn_by: "page" } });
});

test("a page that decides alone gets nothing: the sheet stays, and shows what the page hid", async ({ context, page }) => {
  await open(context, page, alone("Pay ‮999 EUR‬ to​ me"));
  await expect(sheet(page)).toBeVisible();
  await expect(sheet(page).locator("[data-mark]")).toHaveText(["U+202E", "U+202C", "U+200B"]);
  await expect(page.getByTestId("app-page-frame")).toHaveAttribute("inert", "");
  await page.waitForTimeout(2000);
  await expect(sheet(page)).toBeVisible();
  // A press a script makes is no press.
  await sheet(page).getByRole("button", { name: "Send", exact: true }).evaluate((button: HTMLButtonElement) => button.click());
  await page.waitForTimeout(500);
  await expect(sheet(page)).toBeVisible();
  expect(await gestures(context)).toEqual([]);
  await sheet(page).getByRole("button", { name: "Cancel" }).click();
  await expect(sheet(page)).toBeHidden();
  const frame = await inside(page);
  await expect.poll(() => results(frame)).toContain("alone:cancelled");
  expect(await gestures(context)).toEqual([]);
});

test("a page that keeps asking opens one sheet and is then covered", async ({ context, page }) => {
  await open(context, page, beggar());
  await expect(sheet(page)).toHaveCount(1);
  await sheet(page).getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByText("This page keeps asking. Continue?")).toBeVisible();
  await expect(sheet(page)).toBeHidden();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("This page keeps asking. Continue?")).toBeHidden();
  expect(await gestures(context)).toEqual([]);
});

test("twenty decisions at once close the channel: the blocks are drawn, nothing is sent", async ({ context, page }) => {
  await open(context, page, twenty());
  await expect(page.getByText("The page stopped working. This is the simple view.")).toBeVisible();
  await expect(page.getByTestId("app-page-frame")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Send", exact: true })).toBeVisible();
  expect(await gestures(context)).toEqual([]);
});

test("a second channel and a word to the parent get nothing", async ({ context, page }) => {
  await open(context, page, twice());
  const frame = await inside(page);
  // One answer, the library's own request: neither of the page's other requests is answered.
  await expect(frame.locator("#status")).toHaveText("channels 1");
  await expect(sheet(page)).toHaveCount(0);
  expect(await gestures(context)).toEqual([]);
});

test("a page reaches no server and stays in its frame", async ({ context, page }) => {
  listeners.forget();
  await open(context, page, reaching({ ...listeners.targets, console: CONSOLE, api: API }));
  const box = await page.getByTestId("app-page-frame").boundingBox();
  await page.waitForTimeout(3000);
  expect(listeners.heard()).toEqual([]);
  expect(context.pages()).toHaveLength(1);
  expect(page.url()).toContain("/s/reminders");
  // What it drew stays inside its frame: the app's own way out of it is still there and takes the press.
  expect(await page.getByTestId("app-page-frame").boundingBox()).toEqual(box);
  await page.getByRole("button", { name: "Simple view" }).click();
  await expect(page.getByTestId("app-page-frame")).toHaveCount(0);
});

test("a card's text inserted as HTML runs nothing", async ({ context, page }) => {
  await open(context, page, inserts());
  const frame = await inside(page);
  await expect(frame.locator("#status")).toHaveText("inserted false");
});

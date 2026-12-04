import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

/**
 * The Ask panel (S63-56) in a real browser, against the fake API (`e2e-assistants/fake-api.mjs`): it opens from
 * the top-bar field and from the keyboard, sends with Enter, keeps its discussion while the person goes from one
 * page to another, and the question never travels in a URL. Run: `pnpm e2e:assistants` (CI). The Vitest file
 * `ask-panel-host.test.tsx` proves the focus (ticket, project) and the other gestures on their own.
 */
const API = `http://127.0.0.1:${process.env.ASSISTANTS_API_PORT ?? "4200"}/api/v1`;

type Call = { method: string; path: string; body: unknown };
async function calls(request: import("@playwright/test").APIRequestContext): Promise<Call[]> {
  return (await (await request.get(`${API}/__calls`)).json()) as Call[];
}
const panel = (page: import("@playwright/test").Page) => page.getByRole("complementary", { name: "Ask" });

test("opens from the top bar, continues the discussion, sends with Enter, and keeps it across pages", async ({ page, request }) => {
  const urls: string[] = [];
  page.on("request", (r) => urls.push(r.url()));
  await page.goto("/assistants");
  await page.waitForLoadState("networkidle"); // hydrated: a click before that is lost
  await expect(panel(page)).toHaveCount(0);

  await page.getByTestId("ask-field").click();
  await expect(panel(page)).toBeVisible();
  await expect(panel(page).getByText(/Continuing/)).toBeVisible();
  await expect(panel(page).getByRole("button", { name: "New discussion" })).toBeVisible();
  // The cursor is in the box as soon as the panel is open.
  await expect(panel(page).getByLabel("Message")).toBeFocused();

  const question = "Why is the review late? (private question)";
  await panel(page).getByLabel("Message").fill(question);
  await page.keyboard.press("Enter");
  await expect(panel(page).getByText("Ask what went well.").last()).toBeVisible();

  // The turn is sent in the request's body, detached; the opening asked for the latest open discussion.
  const all = await calls(request);
  // Only the panel's openings: the Ask home's journey (ask-home.spec.ts) opens new discussions on the same fake API.
  const panelOpening = (c: Call) => c.method === "POST" && c.path === "/me/conversations" && (c.body as { reuse?: string } | null)?.reuse === "latest_open";
  const opened = all.filter(panelOpening);
  expect(opened).toHaveLength(1);
  expect(opened[0]!.body).toMatchObject({ about: { kind: "organisation" }, reuse: "latest_open" });
  const sent = all.filter((c) => c.path === "/me/conversations/c1/messages");
  expect(sent.at(-1)!.body).toMatchObject({ input: question, detach: true });

  // From one page to another, by the console's own links: the panel stays, on the same discussion, and nothing
  // opens a second one.
  await page.locator('a[href="/agents"]').first().click();
  await expect(page).toHaveURL(/\/agents$/);
  await expect(panel(page)).toBeVisible();
  await expect(panel(page).getByText("Ask what went well.").last()).toBeVisible();
  expect((await calls(request)).filter(panelOpening)).toHaveLength(1);

  // The question was never in a URL, and a reload does not send it again.
  expect(urls.filter((u) => u.includes(encodeURIComponent(question)) || u.includes("private+question") || u.includes("private%20question"))).toEqual([]);
  // Only this test's own question: the other specs of the suite post messages on the same fake API at the same time.
  const mine = async () => (await calls(request)).filter((c) => c.path.endsWith("/messages") && (c.body as { input?: string })?.input === question).length;
  const before = await mine();
  await page.reload();
  await expect(page.getByTestId("ask-field")).toBeVisible();
  expect(await mine()).toBe(before);
});

test("opens with Ctrl+K and with /, but a slash typed in a field stays a slash", async ({ page }) => {
  await page.goto("/assistants");
  await expect(page.getByTestId("ask-field")).toBeVisible();
  // The page is server-rendered: a key pressed before it hydrates is lost, so press until the panel answers.
  await expect(async () => {
    await page.keyboard.press("Control+k");
    await expect(panel(page)).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 15_000 });
  await page.keyboard.press("Escape");
  await expect(panel(page)).toHaveCount(0);

  await page.keyboard.press("/");
  await expect(panel(page)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(panel(page)).toHaveCount(0);

  // In the panel's own box the slash is a character: it writes a slash, and nothing else happens.
  await page.keyboard.press("Control+k");
  const box = panel(page).getByLabel("Message");
  await expect(box).toBeFocused();
  await page.keyboard.type("a/b");
  await expect(box).toHaveValue("a/b");
});

test("the open panel has no accessibility violation", async ({ page }) => {
  await page.goto("/assistants");
  await page.waitForLoadState("networkidle");
  await page.getByTestId("ask-field").click();
  await expect(panel(page).getByLabel("Message")).toBeVisible();
  const result = await new AxeBuilder({ page }).include('aside[aria-label="Ask"]').analyze();
  expect(result.violations).toEqual([]);
});

test("a file pasted on the page under the open panel is not the panel's discussion's (S63-91)", async ({ page, request }) => {
  await page.goto("/assistants");
  await page.waitForLoadState("networkidle"); // hydrated: a click before that is lost
  await page.getByTestId("ask-field").click();
  await expect(panel(page).getByLabel("Message")).toBeVisible();
  await expect(panel(page).getByText(/Continuing/)).toBeVisible();

  // The person clicks the page's own text: the focus is on its <main>, outside the panel.
  await page.locator("main h1").first().click();
  expect(await page.evaluate(() => document.activeElement?.tagName)).toBe("MAIN");
  const pasteOnFocus = (name: string) =>
    page.evaluate((file) => {
      const data = new DataTransfer();
      data.items.add(new File(["# page"], file, { type: "text/markdown" }));
      const event = new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true });
      (document.activeElement ?? document.body).dispatchEvent(event);
      return event.defaultPrevented;
    }, name);
  expect(await pasteOnFocus("meant-for-page.md"), "the panel's discussion left the page's paste alone").toBe(false);
  const chips = panel(page).getByTestId("composer-files").getByRole("listitem");
  await page.waitForTimeout(300); // an upload would have started by now
  await expect(chips).toHaveCount(0);
  const uploaded = async () =>
    (await calls(request))
      .filter((c) => c.method === "POST" && c.path === "/me/conversations/c1/files")
      .flatMap((c) => (c.body as { filenames?: string[] }).filenames ?? []);
  expect(await uploaded()).not.toContain("meant-for-page.md");

  // Aimed inside the panel (its frame, outside the box), the paste is the panel's discussion's.
  await panel(page).focus();
  expect(await pasteOnFocus("meant-for-panel.md"), "the panel's discussion took its own paste").toBe(true);
  await expect(chips).toHaveCount(1);
  await expect(chips.first()).toContainText("meant-for-panel.md");
  await expect.poll(uploaded).toContain("meant-for-panel.md");
  expect(await uploaded()).not.toContain("meant-for-page.md");
});

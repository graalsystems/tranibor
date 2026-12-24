import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * `@` and `/` in a real browser (S109-12, ADR 0362), against the fake API: an object is named by the keyboard, a
 * skill of each owner is used, the message carries their references, and what is typed is never in an address.
 * `tests/ask-assist.test.tsx` proves each rule of the two lists. Run: `pnpm e2e:assistants` (CI).
 */
const API = `http://127.0.0.1:${process.env.ASSISTANTS_API_PORT ?? "4200"}/api/v1`;

type Call = { method: string; path: string; body: { input?: string; mentions?: unknown[] } | null };

async function open(page: Page) {
  await page.goto("/ask");
  await page.waitForLoadState("networkidle");
  const box = page.getByTestId("start-composer").getByLabel("Message");
  await expect(box).toBeFocused();
  return box;
}

/** The body of the message the page has just sent. */
async function sent(page: Page, request: APIRequestContext) {
  await expect(page).toHaveURL(/\/ask\/n\d+$/);
  await expect(page.getByText("Here is where things stand.").first()).toBeVisible();
  const id = new URL(page.url()).pathname.split("/").pop()!;
  const calls = (await (await request.get(`${API}/__calls`)).json()) as Call[];
  return calls.find((c) => c.path === `/me/conversations/${id}/messages`)!.body;
}

test("an object is named with @ by the keyboard, and its reference goes with the message", async ({ page, request }) => {
  const urls: string[] = [];
  page.on("request", (r) => urls.push(r.url()));
  await open(page);
  await page.keyboard.type("Summarise @");
  const list = page.getByRole("listbox");
  // Before a letter: objects are listed already, with the kinds one may keep.
  await expect(list.getByRole("option", { name: /Acme billing/ })).toBeVisible();
  await page.keyboard.type("month-end");
  await expect(list.getByRole("option", { name: /Acme month-end report/ })).toBeVisible();
  await expect(list.getByRole("option", { name: /Acme billing/ })).toHaveCount(0);
  await page.keyboard.press("Enter");
  await expect(list).toHaveCount(0);
  await page.keyboard.type("for the board");
  await page.keyboard.press("Enter");

  const body = await sent(page, request);
  expect(body!.input).toBe('Summarise @"Acme month-end report" for the board');
  expect(body!.mentions).toEqual([{ kind: "artifact", ref: "art-1" }]);
  expect(urls.filter((u) => u.includes("month-end"))).toEqual([]);
});

for (const { owner, group, name, ref } of [
  { owner: "the person", group: "My skills", name: "weekly-summary", ref: "sk-my-summary" },
  { owner: "a project", group: "Project skills", name: "release-notes", ref: "sk-1" },
  { owner: "the organisation", group: "Organisation skills", name: "house-tone", ref: "sk-tone" },
])
  test(`a skill of ${owner} is named with / and goes with the message by its id`, async ({ page, request }) => {
    await open(page);
    await page.keyboard.type(`/${name.slice(0, 5)}`);
    const option = page.getByRole("listbox").getByRole("group", { name: group }).getByRole("option", { name: new RegExp(`/${name}`) });
    await expect(option).toBeVisible();
    await page.keyboard.press("Enter");
    await page.keyboard.type("this week, in ten lines");
    await page.keyboard.press("Enter");
    const body = await sent(page, request);
    expect(body!.input).toBe(`/${name} this week, in ten lines`);
    expect(body!.mentions).toEqual([{ kind: "skill", ref }]);
  });

test("the two lists have no accessibility violation", async ({ page }) => {
  await open(page);
  for (const sign of ["@", "/"]) {
    await page.keyboard.type(sign);
    await expect(page.getByTestId("composer-assist")).toBeVisible();
    await expect(page.getByRole("listbox").getByRole("option").first()).toBeVisible();
    const { violations } = await new AxeBuilder({ page }).include('[data-testid="start-composer"]').analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(" | ")}`)).toEqual([]);
    await page.keyboard.press("Backspace");
  }
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("the list fits the screen, the kinds scroll in their row, and a tap names the object", async ({ page }) => {
    await open(page);
    await page.keyboard.type("@");
    const list = page.getByTestId("composer-assist");
    await expect(list.getByRole("option", { name: /Acme billing/ })).toBeVisible();
    const box = (await list.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(390);
    expect(box.y).toBeGreaterThanOrEqual(0);
    expect(box.y + box.height).toBeLessThanOrEqual(844);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await page.keyboard.type("leave");
    await list.getByRole("option", { name: /Leave policy/ }).tap();
    await expect(page.getByTestId("start-composer").getByLabel("Message")).toHaveValue('@"Leave policy" ');
  });
});

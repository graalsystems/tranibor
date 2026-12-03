import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

/**
 * The Ask home and its list (S63-90) in a real browser, against the fake API (`e2e-assistants/fake-api.mjs`):
 * asking from the start screen opens a NEW discussion and streams its answer there, a file given before sending
 * goes to that discussion, Ctrl+Shift+O comes back to the start screen, and the list's actions sit in a menu.
 * Run: `pnpm e2e:assistants` (CI). `tests/ask-start.test.tsx` and `tests/ask-discussions.test.tsx` prove each
 * gesture on its own.
 */
const API = `http://127.0.0.1:${process.env.ASSISTANTS_API_PORT ?? "4200"}/api/v1`;

type Call = { method: string; path: string; body: unknown };
async function calls(request: import("@playwright/test").APIRequestContext): Promise<Call[]> {
  return (await (await request.get(`${API}/__calls`)).json()) as Call[];
}

test("asking on the start screen opens a new discussion and streams the answer there", async ({ page, request }) => {
  const urls: string[] = [];
  page.on("request", (r) => urls.push(r.url()));
  await page.goto("/ask");
  await page.waitForLoadState("networkidle");
  const question = "What changed on billing this week? (home question)";
  const box = page.getByTestId("start-composer").getByLabel("Message");
  await expect(box).toBeFocused();
  await box.fill(question);
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(/\/ask\/n\d+$/);
  const id = new URL(page.url()).pathname.split("/").pop()!;
  await expect(page.getByText(question).first()).toBeVisible();
  await expect(page.getByText("Here is where things stand.").first()).toBeVisible();

  const all = await calls(request);
  const opening = all.filter((c) => c.method === "POST" && c.path === "/me/conversations" && (c.body as { reuse?: string } | null)?.reuse === undefined);
  expect(opening.at(-1)!.body).toEqual({ org: "northwind", about: { kind: "organisation" } });
  const sent = all.filter((c) => c.path === `/me/conversations/${id}/messages`);
  expect(sent).toHaveLength(1);
  expect(sent[0]!.body).toMatchObject({ input: question });
  // The question never travelled in a URL.
  expect(urls.filter((u) => u.includes("home%20question") || u.includes("home+question"))).toEqual([]);
});

test("a file given before sending goes to the new discussion, and the message is about it", async ({ page, request }) => {
  await page.goto("/ask");
  await page.waitForLoadState("networkidle");
  await page.getByTestId("start-file-input").setInputFiles({ name: "notes.md", mimeType: "text/markdown", buffer: Buffer.from("# Notes") });
  await expect(page.getByTestId("start-files")).toContainText("notes.md");
  await page.getByTestId("start-composer").getByLabel("Message").fill("Summarise my notes");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page).toHaveURL(/\/ask\/n\d+$/);
  const id = new URL(page.url()).pathname.split("/").pop()!;
  await expect(page.getByText("Here is where things stand.").first()).toBeVisible();
  const all = await calls(request);
  expect(all.filter((c) => c.method === "POST" && c.path === `/me/conversations/${id}/files`)).toHaveLength(1);
  expect(all.find((c) => c.path === `/me/conversations/${id}/messages`)!.body).toMatchObject({ input: "Summarise my notes", files: [`${id}-f1`] });
});

test("Ctrl+Shift+O and New discussion come back to the start screen; a row's actions are in its menu", async ({ page }) => {
  await page.goto("/ask/c1");
  await expect(page.getByText("Start with")).toBeVisible();
  await expect(async () => {
    await page.keyboard.press("Control+Shift+O");
    await expect(page).toHaveURL(/\/ask$/, { timeout: 1000 });
  }).toPass({ timeout: 15_000 });
  await expect(page.getByTestId("start-composer").getByLabel("Message")).toBeFocused();

  const list = page.getByRole("navigation", { name: "Your discussions" });
  await list.getByRole("link", { name: "Preparing Ada" }).click();
  await expect(page).toHaveURL(/\/ask\/c1$/);
  await list.getByRole("link", { name: /New discussion/ }).click();
  await expect(page).toHaveURL(/\/ask$/);

  const row = list.getByTestId("discussion-row").filter({ hasText: "Summary of the security review" });
  await expect(row).toContainText("Expires in 3 d");
  await row.hover();
  await row.getByRole("button", { name: "More actions for Summary of the security review" }).click();
  await expect(page.getByRole("menuitem")).toHaveText(["Pin", "Rename", "Delete"]);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
});

test.describe("on a touch screen", () => {
  // A phone: a coarse pointer, no hover. The rows' "⋯" is always there, and the age and the expiry stay beside it.
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("a row in the drawer keeps its age and its expiry warning next to its menu", async ({ page }) => {
    await page.goto("/ask");
    expect(await page.evaluate(() => window.matchMedia("(pointer: coarse)").matches)).toBe(true);
    await page.getByRole("button", { name: "Your discussions" }).tap();
    const drawer = page.getByRole("dialog", { name: "Your discussions" });
    const row = drawer.getByTestId("discussion-row").filter({ hasText: "Summary of the security review" });
    await expect(row.getByText("Expires in 3 d")).toBeVisible();
    await expect(drawer.getByTestId("discussion-row").filter({ hasText: "Preparing Ada" }).getByTestId("discussion-age")).toBeVisible();
    // Its menu taken in hand and put back: the focus stays in the row, and the warning with it.
    const more = row.getByRole("button", { name: "More actions for Summary of the security review" });
    await expect(more).toBeVisible();
    await more.tap();
    await expect(page.getByRole("menuitem")).toHaveText(["Pin", "Rename", "Delete"]);
    await page.keyboard.press("Escape");
    await expect(more).toBeFocused();
    await expect(row.getByText("Expires in 3 d")).toBeVisible();
  });
});

test("the start screen and its list have no accessibility violation",async ({ page }) => {
  await page.goto("/ask");
  await page.waitForLoadState("networkidle");
  await expect(page.getByRole("navigation", { name: "Your discussions" }).getByTestId("discussion-row").first()).toBeVisible();
  const result = await new AxeBuilder({ page }).include("#content").analyze();
  expect(result.violations).toEqual([]);
});

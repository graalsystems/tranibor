import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

/**
 * The console's search (OR-1204-23, ADR 0266) in a real browser, against the fake API (`e2e-assistants/fake-api.mjs`):
 * a dialog centred over the page that moves nothing, opened from the top bar's field and with Ctrl+K, results
 * grouped by kind that open their page, and "Ask the assistant" that opens a new discussion whose page sends the
 * question once, never in a URL. Run: `pnpm e2e:assistants` (CI). `tests/global-search.test.tsx` proves the
 * keyboard, the pages offered and the refusals on their own.
 */
const API = `http://127.0.0.1:${process.env.ASSISTANTS_API_PORT ?? "4200"}/api/v1`;

type Call = { method: string; path: string; body: unknown };
async function calls(request: import("@playwright/test").APIRequestContext): Promise<Call[]> {
  return (await (await request.get(`${API}/__calls`)).json()) as Call[];
}
const dialog = (page: import("@playwright/test").Page) => page.getByRole("dialog", { name: "Search" });

test("opens over the page without moving it, finds by kind, and opens a result", async ({ page }) => {
  await page.goto("/assistants");
  await page.waitForLoadState("networkidle"); // hydrated: a click before that is lost
  const heading = page.getByRole("heading", { level: 1 }).first();
  const before = await heading.boundingBox();

  await page.getByTestId("ask-field").click();
  await expect(dialog(page)).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Search or ask" })).toBeFocused();
  // The page under the dialog has not moved: the side panel that pushed it aside is gone.
  expect(await heading.boundingBox()).toEqual(before);

  await page.keyboard.type("coach");
  await expect(dialog(page).getByRole("group", { name: "Agents" })).toBeVisible();
  await expect(dialog(page).getByRole("group", { name: "Work items" })).toBeVisible();
  expect((await new AxeBuilder({ page }).include('[role="dialog"]').analyze()).violations).toEqual([]);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/agents\/coach-agent$/);
  await expect(dialog(page)).toHaveCount(0);
});

test("asks the assistant from the search: a new discussion that sends the question once, never in a URL", async ({ page, request }) => {
  const urls: string[] = [];
  page.on("request", (r) => urls.push(r.url()));
  await page.goto("/assistants");
  await expect(page.getByTestId("ask-field")).toBeVisible();
  // The page is server-rendered: a key pressed before it hydrates is lost, so press until the dialog answers.
  await expect(async () => {
    await page.keyboard.press("Control+k");
    await expect(dialog(page)).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 15_000 });
  const question = "How do I open the review? (private question)";
  await page.keyboard.type(question);
  await expect(dialog(page).getByText(`Ask the assistant: “${question}”`)).toBeVisible();
  await page.keyboard.press("Control+Enter");
  await expect(page).toHaveURL(/\/ask\/n\d+$/);
  const id = new URL(page.url()).pathname.split("/").at(-1)!;
  // The discussion's page sends the question it was handed, once, and shows the answer.
  await expect(page.getByText("Here is where things stand.").last()).toBeVisible();

  const all = await calls(request);
  const opened = all.filter((c) => c.method === "POST" && c.path === "/me/conversations");
  expect(opened.at(-1)!.body).toMatchObject({ about: { kind: "organisation" } });
  expect(opened.at(-1)!.body).not.toHaveProperty("reuse");
  const sent = all.filter((c) => c.path === `/me/conversations/${id}/messages`);
  expect(sent).toHaveLength(1);
  expect(sent[0]!.body).toMatchObject({ input: question });
  // Nothing typed reaches an address, whatever pause the person made: no prefix of the question in any URL.
  // The search box searched it as it was typed, in the body of `POST /orgs/{org}/search`.
  const readable = urls.map((u) => decodeURIComponent(u.replaceAll("+", " ")).toLowerCase());
  const prefixes = Array.from({ length: question.length - 3 }, (_, i) => question.slice(0, i + 4).toLowerCase());
  expect(prefixes.filter((p) => readable.some((u) => u.includes(p)))).toEqual([]);
  const searched = all.filter((c) => c.path.startsWith("/orgs/") && c.path.endsWith("/search"));
  expect(searched.length).toBeGreaterThan(0);
  expect(searched.every((c) => c.method === "POST")).toBe(true);
});

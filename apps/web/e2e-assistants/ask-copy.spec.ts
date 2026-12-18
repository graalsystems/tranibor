import { expect, test, type Locator } from "@playwright/test";

/**
 * Copying a message of a discussion (S63-135), in a real browser: the selection can be seen on the person's
 * bubble, Ctrl+C takes it, and the Copy button under a question and under an answer fills the clipboard.
 * Run: `pnpm e2e:assistants` (CI).
 */
const DISCUSSION = {
  id: "c1",
  title: "Preparing Ada",
  agent: "coach",
  agent_version: 1,
  installation_id: "i1",
  status: "open",
  turns: 1,
  cost_usd: 0.01,
  created_at: "2026-11-10T10:00:00Z",
  last_activity_at: "2026-11-10T10:00:00Z",
  messages: [
    { role: "user", content: "How do I open the meeting?" },
    { role: "assistant", content: "Start with a question.", response: 1 },
  ],
};

test.use({ permissions: ["clipboard-read", "clipboard-write"] });

test.beforeEach(async ({ page }) => {
  await page.route(
    (url) => url.pathname === "/api/v1/me/conversations/c1",
    (route) => (route.request().method() === "GET" ? route.fulfill({ json: DISCUSSION }) : route.fallback()),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/me/conversations/c1/actions",
    (route) => route.fulfill({ json: { items: [] } }),
  );
  await page.goto("/ask/c1");
});

const colours = (text: Locator) =>
  text.evaluate((el) => ({ ground: getComputedStyle(el).backgroundColor, selected: getComputedStyle(el, "::selection").backgroundColor }));

test("a selected question can be seen and copied with the keyboard", async ({ page }) => {
  const bubble = page.locator("main").getByText("How do I open the meeting?", { exact: true });
  await bubble.click({ clickCount: 3 });
  expect(await page.evaluate(() => getSelection()?.toString().trim())).toBe("How do I open the meeting?");
  const { ground, selected } = await colours(bubble);
  expect(selected, "the selection is not the bubble's own colour").not.toBe(ground);
  await page.keyboard.press("ControlOrMeta+c");
  expect((await page.evaluate(() => navigator.clipboard.readText())).trim()).toBe("How do I open the meeting?");
});

for (const [message, words] of [
  ["question", "How do I open the meeting?"],
  ["answer", "Start with a question."],
] as const) {
  test(`the Copy button under the ${message} fills the clipboard`, async ({ page }) => {
    const said = page.locator("main").getByTestId(message);
    await said.hover();
    await said.getByRole("button", { name: "Copy", exact: true }).click();
    await expect(said.getByRole("button", { name: "Copied" })).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(words);
  });
}

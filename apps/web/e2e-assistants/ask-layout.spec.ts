import { expect, test, type Page } from "@playwright/test";

/**
 * Where the box of a discussion sits (S63-91): at the bottom of the window, on the full page and in the side
 * panel, even when the discussion is one exchange long, as on claude.ai, ChatGPT or Onyx. The other specs share
 * the fake API's `c1` and add turns to it: here the browser is served its own one-exchange `c1`, with no
 * proposal, so the thread is short whatever ran before. Run: `pnpm e2e:assistants` (CI).
 */
const SHORT = {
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
    { role: "assistant", content: "Start with **a question**.", response: 1 },
  ],
};

async function shortDiscussion(page: Page) {
  await page.route(
    (url) => url.pathname === "/api/v1/me/conversations/c1",
    (route) => (route.request().method() === "GET" ? route.fulfill({ json: SHORT }) : route.fallback()),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/me/conversations",
    (route) => (route.request().method() === "POST" ? route.fulfill({ json: SHORT }) : route.fallback()),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/me/conversations/c1/actions",
    (route) => route.fulfill({ json: { items: [] } }),
  );
}

const ON_PAGE = 'main [data-testid="ask-thread"]';
const IN_PANEL = 'aside[aria-label="Ask"] [data-testid="ask-thread"]';

/** How far the box's bottom is from the window's bottom, and how much empty room lies between the answer and the box. */
function measure(page: Page, thread: string) {
  return page.evaluate((selector) => {
    const root = document.querySelector(selector)!;
    const form = root.querySelector('[data-testid="composer"]')!.getBoundingClientRect();
    const answer = root.querySelector('[data-testid="answer"]')!.getBoundingClientRect();
    return { gap: Math.round(window.innerHeight - form.bottom), room: Math.round(form.top - answer.bottom) };
  }, thread);
}

for (const size of [
  { width: 1440, height: 900 },
  { width: 390, height: 844 },
]) {
  test(`a short discussion's box sits at the bottom of the full page at ${size.width}x${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await shortDiscussion(page);
    await page.goto("/ask/c1");
    const thread = page.locator(ON_PAGE);
    await expect(thread.getByText("Start with")).toBeVisible();
    await expect(thread.getByTestId("composer")).toBeVisible();
    await expect
      .poll(async () => (await measure(page, ON_PAGE)).gap, { message: "the box's bottom is at the window's bottom" })
      .toBeLessThanOrEqual(24);
    const { gap, room } = await measure(page, ON_PAGE);
    expect(gap, "the box is inside the window").toBeGreaterThanOrEqual(0);
    // The discussion is short: the room under the answer is empty, and the box is past it, not under the answer.
    expect(room, "empty room between the answer and the box").toBeGreaterThan(150);
  });

  test(`a short discussion's box sits at the bottom of the side panel at ${size.width}x${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await shortDiscussion(page);
    await page.goto("/assistants");
    await page.waitForLoadState("networkidle"); // hydrated: a key pressed before that is lost
    const panel = page.getByRole("complementary", { name: "Ask" });
    await expect(async () => {
      await page.keyboard.press("Control+k");
      await expect(panel).toBeVisible({ timeout: 1000 });
    }).toPass({ timeout: 15_000 });
    const thread = panel.getByTestId("ask-thread");
    await expect(thread.getByText("Start with")).toBeVisible();
    await expect
      .poll(async () => (await measure(page, IN_PANEL)).gap, { message: "the box's bottom is at the panel's bottom" })
      .toBeLessThanOrEqual(24);
    const { gap, room } = await measure(page, IN_PANEL);
    expect(gap, "the box is inside the window").toBeGreaterThanOrEqual(0);
    expect(room, "empty room between the answer and the box").toBeGreaterThan(150);
  });
}

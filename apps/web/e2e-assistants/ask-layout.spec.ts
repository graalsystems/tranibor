import { expect, test, type Page } from "@playwright/test";

/**
 * Where the box of a discussion sits (S63-91): at the bottom of the window, even when the discussion is one
 * exchange long, as on claude.ai, ChatGPT or Onyx; from 1024 px the discussion scrolls in its own column (S63-90),
 * below it the page scrolls. A long discussion read from its top keeps the box there too (sticky). The other
 * specs share the fake API's `c1` and add turns to it: here the browser is served its own `c1` (one exchange, or
 * twenty), with no proposal, so the thread is as long as the test says whatever ran before.
 * Run: `pnpm e2e:assistants` (CI).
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

/** The same discussion, twenty exchanges long: taller than any window. */
const LONG = {
  ...SHORT,
  turns: 20,
  messages: Array.from({ length: 20 }, (_, n) => [
    { role: "user", content: `Question ${n + 1}: how do I open the meeting?` },
    { role: "assistant", content: `Answer ${n + 1}. Start with **a question**, then listen.\n\nKeep it short.`, response: n + 1 },
  ]).flat(),
};

async function shortDiscussion(page: Page, served: typeof SHORT = SHORT) {
  await page.route(
    (url) => url.pathname === "/api/v1/me/conversations/c1",
    (route) => (route.request().method() === "GET" ? route.fulfill({ json: served }) : route.fallback()),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/me/conversations/c1/actions",
    (route) => route.fulfill({ json: { items: [] } }),
  );
}

const ON_PAGE = 'main [data-testid="ask-thread"]';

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

  test(`a long discussion's box stays at the bottom while it is read from the top at ${size.width}x${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await shortDiscussion(page, LONG);
    await page.goto("/ask/c1");
    const thread = page.locator(ON_PAGE);
    await expect(thread.getByText("Answer 20.")).toBeVisible();
    // Back to the first question, in whichever box scrolls (the column from 1024 px, the page below).
    await page.evaluate(() => {
      window.scrollTo(0, 0);
      document.querySelectorAll("main *").forEach((el) => {
        if (el.scrollHeight > el.clientHeight + 1 && getComputedStyle(el).overflowY !== "visible") el.scrollTop = 0;
      });
    });
    await expect(thread.getByText("Question 1:")).toBeInViewport();
    const box = await page.evaluate((selector) => {
      const form = document.querySelector(selector)!.querySelector('[data-testid="composer"]')!.getBoundingClientRect();
      return { gap: Math.round(window.innerHeight - form.bottom) };
    }, ON_PAGE);
    expect(box.gap, "the box's bottom is at the window's bottom").toBeLessThanOrEqual(24);
    expect(box.gap, "the box is inside the window").toBeGreaterThanOrEqual(0);
  });
}

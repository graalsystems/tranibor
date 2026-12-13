import { expect, test, type Page } from "@playwright/test";

/**
 * The preview of a file Ask wrote, beside the discussion (ADR 0293): on a laptop the discussion keeps a readable
 * column and its box (the list of discussions gives its room), on a phone the panel covers the page and closes.
 * The browser is served its own `c1`, as in `ask-layout.spec.ts`. Run: `pnpm e2e:assistants` (CI).
 */
const FILE = { id: "f1", filename: "Northwind.md", size: 42, created_at: "2026-12-13T10:00:00Z", state: "ready", title: "Northwind", kind: "document" };
const DISCUSSION = {
  id: "c1",
  title: "Northwind in three points",
  agent: "ask",
  agent_version: 1,
  status: "open",
  turns: 1,
  cost_usd: 0.01,
  created_at: "2026-12-13T10:00:00Z",
  last_activity_at: "2026-12-13T10:00:00Z",
  messages: [
    { role: "user", content: "Write a page on Northwind" },
    { role: "assistant", content: "The page is ready: who they are, what they do.", response: 1, files: [FILE] },
  ],
};

async function open(page: Page) {
  await page.route(
    (url) => url.pathname.startsWith("/api/v1/me/conversations/c1"),
    (route) => {
      const { pathname } = new URL(route.request().url());
      if (pathname.endsWith("/c1")) return route.fulfill({ json: DISCUSSION });
      if (pathname.endsWith("/files/f1/content"))
        return route.fulfill({ body: "# Who we are\n\nA trading house.", headers: { "Content-Type": "text/markdown", "Content-Disposition": "attachment; filename*=UTF-8''Northwind.md" } });
      return route.fulfill({ json: { items: [] } });
    },
  );
  await page.goto("/ask/c1");
  await page.getByRole("button", { name: "Preview Northwind.md" }).click();
  const panel = page.getByRole("complementary", { name: "Preview of Northwind.md" });
  await expect(panel.getByRole("heading", { name: "Who we are" })).toBeVisible();
  return panel;
}

for (const width of [1280, 1440, 1920]) {
  test(`the file and the discussion are side by side at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const panel = await open(page);
    const box = (await page.getByTestId("composer").boundingBox())!;
    const aside = (await panel.boundingBox())!;
    expect(box.x + box.width, "the panel covers none of the box").toBeLessThanOrEqual(aside.x);
    expect(box.width, "the discussion keeps a column to read and write in").toBeGreaterThan(380);
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    await expect(page.getByRole("button", { name: "Preview Northwind.md" })).toBeFocused();
  });
}

test("on a phone the panel covers the page, and the file downloads from its card", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const panel = await open(page);
  expect((await panel.boundingBox())!.width).toBeCloseTo(390, 0);
  await panel.getByRole("button", { name: "Close" }).click();
  await expect(panel).toBeHidden();
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download Northwind.md" }).click();
  expect((await download).suggestedFilename()).toBe("Northwind.md");
});

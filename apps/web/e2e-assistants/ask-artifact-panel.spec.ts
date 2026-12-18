import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

/**
 * The preview of an artifact Ask wrote, beside the discussion (S95-03, ADR 0295 §4): on a laptop the discussion
 * keeps a readable column and its box (the list of discussions gives its room), on a phone the panel covers the
 * page and closes. The export is a real docx, read by the viewer a ticket uses; the source is its Markdown.
 * The browser is served its own `c1`, as in `ask-layout.spec.ts`. Run: `pnpm e2e:assistants` (CI).
 */
const ARTIFACT = { id: "a1", name: "northwind", title: "Northwind", version: 2, layout: "document" };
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
    { role: "assistant", content: "The page is ready: who they are, what they do.", response: 1, artifacts: [ARTIFACT] },
  ],
};
const revision = (version: number) => ({ name: "northwind", type: "markdown", kind: "markdown", media_type: "text/markdown", version, digest: `sha256:${"0".repeat(64)}`, size: 42, produced_by: { run_id: "assistant:c1" }, created_at: "2026-12-13T10:00:00Z" });
const HEAD = { ...ARTIFACT, org: "acme", origin: "c1", type: "markdown", media_type: "text/markdown", size: 42, created_at: "2026-12-13T10:00:00Z", updated_at: "2026-12-13T10:00:00Z", versions: { items: [revision(2), revision(1)], meta: { has_more: false } } };
const MEMO = readFileSync(fileURLToPath(new URL("../tests/fixtures/office/memo.docx", import.meta.url)));
const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

async function open(page: Page) {
  const asked: string[] = [];
  await page.route(
    (url) => url.pathname.startsWith("/api/v1/me/conversations/c1"),
    (route) => (new URL(route.request().url()).pathname.endsWith("/c1") ? route.fulfill({ json: DISCUSSION }) : route.fulfill({ json: { items: [] } })),
  );
  await page.route(
    (url) => url.pathname.startsWith("/api/v1/artifacts/a1"),
    (route) => {
      const url = new URL(route.request().url());
      if (url.pathname.endsWith("/a1")) return route.fulfill({ json: HEAD });
      asked.push(`${url.pathname.split("/versions/")[1]}${url.search}`);
      if (url.searchParams.get("format") === "md")
        return route.fulfill({ body: "# Who we are\n\nA trading house.", headers: { "Content-Type": "text/markdown; charset=utf-8", "Content-Disposition": "attachment; filename*=UTF-8''Northwind.md" } });
      return route.fulfill({ body: MEMO, headers: { "Content-Type": DOCX, "Content-Disposition": "attachment; filename*=UTF-8''Northwind.docx" } });
    },
  );
  await page.goto("/ask/c1");
  await page.getByRole("button", { name: "Preview Northwind, version 2" }).click();
  const panel = page.getByRole("complementary", { name: "Preview of Northwind" });
  // The export, in the Word viewer of a ticket's artifacts.
  await expect(panel.getByTestId("office-docx").getByRole("heading", { name: "Board memo" })).toBeVisible();
  return { panel, asked };
}

for (const width of [1280, 1440, 1920]) {
  test(`the artifact and the discussion are side by side at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const { panel } = await open(page);
    const box = (await page.getByTestId("composer").boundingBox())!;
    const aside = (await panel.boundingBox())!;
    expect(box.x + box.width, "the panel covers none of the box").toBeLessThanOrEqual(aside.x);
    expect(box.width, "the discussion keeps a column to read and write in").toBeGreaterThan(380);
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    await expect(page.getByRole("button", { name: "Preview Northwind, version 2" })).toBeFocused();
  });
}

test("the panel lists the server's versions, shows the source and exports the version in view", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { panel, asked } = await open(page);
  await expect(panel.getByLabel("Version").getByRole("option")).toHaveText(["Version 2 (latest)", "Version 1"]);
  await panel.getByRole("tab", { name: "Source" }).click();
  await expect(panel.getByRole("heading", { name: "Who we are" })).toBeVisible();
  await panel.getByLabel("Version").selectOption("1");
  await expect(panel.getByRole("heading", { name: "Who we are" })).toBeVisible();
  expect(asked).toEqual(["2/export?format=docx", "2/export?format=md", "1/export?format=md"]);
  await expect(panel.getByRole("link", { name: "Download Northwind as DOCX" })).toHaveAttribute("href", /\/artifacts\/a1\/versions\/1\/export\?format=docx$/);
});

test("on a phone the panel covers the page, and the export downloads from its card", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { panel } = await open(page);
  expect((await panel.boundingBox())!.width).toBeCloseTo(390, 0);
  await panel.getByRole("button", { name: "Close" }).click();
  await expect(panel).toBeHidden();
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download Northwind as DOCX" }).click();
  expect((await download).suggestedFilename()).toBe("Northwind.docx");
});

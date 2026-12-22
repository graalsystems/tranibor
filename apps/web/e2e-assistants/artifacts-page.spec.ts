import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

/**
 * The Artifacts page in a real browser (S95-04, ADR 0295 §6): what the person kept, opened in the viewer the Ask
 * panel uses, the keeping changed from that viewer, and the two gestures of the list. The browser is served its
 * own artifacts, which remember what was asked of them, as in `ask-artifact-panel.spec.ts`.
 * Run: `pnpm e2e:assistants` (CI).
 */
const MEMO = readFileSync(fileURLToPath(new URL("../tests/fixtures/office/memo.docx", import.meta.url)));
const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const revision = (name: string, version: number) => ({ name, type: "markdown", kind: "markdown", media_type: "text/markdown", version, digest: `sha256:${"0".repeat(64)}`, size: 42, produced_by: { run_id: "assistant:c1" }, created_at: "2026-12-13T10:00:00Z" });
const head = (id: string, title: string, more: Record<string, unknown> = {}) => ({
  id,
  name: title.toLowerCase(),
  title,
  layout: "document",
  org: "acme",
  origin: "c1",
  origin_exists: true,
  kept: true,
  kept_at: "2026-12-13T11:00:00Z",
  version: 2,
  type: "markdown",
  media_type: "text/markdown",
  size: 42,
  restricted: false,
  created_at: "2026-12-13T10:00:00Z",
  updated_at: "2026-12-13T10:30:00Z",
  ...more,
});

/** The person's artifacts as the API holds them for this page, and what was asked of them. */
async function serve(page: Page) {
  let held: ReturnType<typeof head>[] = [head("a1", "Northwind"), head("a2", "Review", { origin: "c-erased", origin_exists: false, version: 1, restricted: true })];
  const asked: string[] = [];
  await page.route(
    (url) => url.pathname === "/api/v1/me/artifacts",
    (route) => {
      const kept = new URL(route.request().url()).searchParams.get("kept");
      return route.fulfill({ json: { items: held.filter((a) => kept === null || String(a.kept) === kept), meta: { has_more: false, next_cursor: null } } });
    },
  );
  await page.route(
    (url) => url.pathname.startsWith("/api/v1/artifacts/"),
    (route) => {
      const url = new URL(route.request().url());
      const method = route.request().method();
      const [id, ...rest] = url.pathname.replace("/api/v1/artifacts/", "").split("/");
      const artifact = held.find((a) => a.id === id);
      if (!artifact) return route.fulfill({ status: 404, json: { title: "Artifact not found" } });
      const what = rest.join("/");
      if (method !== "GET") asked.push(`${method} ${id}${what ? `/${what}` : ""}`);
      if (what === "keep") {
        if (method === "DELETE" && !artifact.origin_exists)
          return route.fulfill({ status: 409, contentType: "application/problem+json", body: JSON.stringify({ title: "State conflict", status: 409, detail: "the discussion that wrote this artifact no longer exists", code: "discussion_gone" }) });
        artifact.kept = method === "PUT";
        return route.fulfill({ json: artifact });
      }
      if (what === "" && method === "DELETE") {
        held = held.filter((a) => a !== artifact);
        return route.fulfill({ status: 204 });
      }
      if (what === "") {
        const versions = Array.from({ length: artifact.version as number }, (_, index) => revision(artifact.name, (artifact.version as number) - index));
        return route.fulfill({ json: { ...artifact, versions: { items: versions, meta: { has_more: false } } } });
      }
      if (url.searchParams.get("format") === "md") return route.fulfill({ body: "# Who we are\n\nA trading house.", headers: { "Content-Type": "text/markdown; charset=utf-8" } });
      return route.fulfill({ body: MEMO, headers: { "Content-Type": DOCX } });
    },
  );
  return { asked };
}

test("the page lists what was kept and opens one in the viewer of the Ask panel", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await serve(page);
  await page.goto("/");
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Artifacts" }).click();
  await expect(page).toHaveURL(/\/artifacts$/);
  await expect(page.getByRole("heading", { level: 1, name: "Artifacts" })).toBeVisible();
  const table = page.getByRole("table", { name: "Artifacts you kept" });
  const northwind = table.getByTestId("artifact-a1");
  await expect(northwind).toContainText("Document");
  await expect(northwind).toContainText("Version 2");
  await expect(northwind.getByRole("link", { name: "Open the discussion" })).toHaveAttribute("href", "/ask/c1");
  const review = table.getByTestId("artifact-a2");
  await expect(review).toContainText("Restricted");
  await expect(review).toContainText("Erased");
  await expect(review.getByRole("link")).toHaveCount(0);

  const before = (await table.boundingBox())!;
  await northwind.getByRole("button", { name: "Open Northwind" }).click();
  const panel = page.getByRole("dialog", { name: "Preview of Northwind" });
  await expect(panel.getByTestId("office-docx").getByRole("heading", { name: "Board memo" })).toBeVisible();
  await expect(panel.getByLabel("Version").getByRole("option")).toHaveText(["Version 2 (latest)", "Version 1"]);
  await expect(panel.getByRole("button", { name: "Keep" })).toHaveAttribute("aria-pressed", "true");
  await panel.getByRole("tab", { name: "Source" }).click();
  await expect(panel.getByRole("heading", { name: "Who we are" })).toBeVisible();
  // The panel lies over the list (S91-36): the list keeps the width it had before the panel opened, and a click
  // anywhere else on the page closes the panel.
  const aside = (await panel.boundingBox())!;
  const list = (await table.boundingBox())!;
  expect(list.width, "the list is not squeezed beside the panel").toBeCloseTo(before.width, 0);
  expect(aside.x, "the panel sits over the list's right side").toBeLessThan(list.x + list.width);
  await page.getByRole("heading", { level: 1, name: "Artifacts" }).click();
  await expect(panel).toBeHidden();
  expect((await table.boundingBox())!.width).toBeCloseTo(before.width, 0);
});

test("an artifact stops being kept from its viewer and leaves the list; one whose discussion is gone says why it cannot", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { asked } = await serve(page);
  await page.goto("/artifacts");
  const table = page.getByRole("table", { name: "Artifacts you kept" });
  await table.getByRole("button", { name: "Open Northwind" }).click();
  const panel = page.getByRole("dialog", { name: "Preview of Northwind" });
  const keep = panel.getByRole("button", { name: "Keep" });
  await expect(keep).toHaveAttribute("aria-pressed", "true");
  await keep.click();
  await expect(keep).toHaveAttribute("aria-pressed", "false");
  await expect(table.getByTestId("artifact-a1")).toHaveCount(0);
  // Still in view: kept again, it is back in the list.
  await keep.click();
  await expect(keep).toHaveAttribute("aria-pressed", "true");
  await expect(table.getByTestId("artifact-a1")).toBeVisible();
  await page.keyboard.press("Escape");

  await table.getByTestId("artifact-a2").getByRole("checkbox", { name: "Select this row" }).check();
  await page.getByRole("button", { name: "Stop keeping" }).click();
  await expect(page.getByTestId("artifacts-outcome")).toContainText("Review: its discussion no longer exists, so it cannot stop being kept: erase it instead");
  await expect(table.getByTestId("artifact-a2")).toBeVisible();
  expect(asked).toEqual(["DELETE a1/keep", "PUT a1/keep", "DELETE a2/keep"]);
});

test("an artifact is erased after a confirmation that names it", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const { asked } = await serve(page);
  await page.goto("/artifacts");
  const table = page.getByRole("table", { name: "Artifacts you kept" });
  await table.getByTestId("artifact-a2").getByRole("checkbox", { name: "Select this row" }).check();
  await page.getByRole("button", { name: "Erase", exact: true }).click();
  await expect(page.getByText("Erase Review? Every version of it is erased, and this cannot be undone.")).toBeVisible();
  expect(asked).toEqual([]);
  await page.getByRole("button", { name: "Erase Review" }).click();
  await expect(table.getByTestId("artifact-a2")).toHaveCount(0);
  await expect(table.getByTestId("artifact-a1")).toBeVisible();
  expect(asked).toEqual(["DELETE a2"]);
});

test("on a phone the list fits the screen and the viewer covers it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await serve(page);
  await page.goto("/artifacts");
  const table = page.getByRole("table", { name: "Artifacts you kept" });
  await expect(table.getByTestId("artifact-a1")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth), "the page does not scroll sideways").toBeLessThanOrEqual(390);
  await table.getByRole("button", { name: "Open Northwind" }).click();
  const panel = page.getByRole("dialog", { name: "Preview of Northwind" });
  expect((await panel.boundingBox())!.width).toBeCloseTo(390, 0);
  await panel.getByRole("button", { name: "Close" }).click();
  await expect(panel).toBeHidden();
});

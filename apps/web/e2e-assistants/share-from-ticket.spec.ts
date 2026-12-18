import { expect, test, type Page } from "@playwright/test";

/**
 * Sharing an output of a ticket in a real browser (S95-11, ADR 0295 §14): from the ticket's artifact tab with a
 * colleague who does not read the ticket, then a later version of the ticket published to them, then the copy among
 * the person's own artifacts with the way back to the ticket. The browser is served one ticket and its output, which
 * remember what was asked of them, as in `artifact-sharing.spec.ts`: the API's own rules are proven by its tests.
 * Run: `pnpm e2e:assistants` (CI).
 */
const ITEM = {
  id: "w1",
  project_slug: "billing-api",
  tracker_key: "PAY-42",
  title: "Refund a payment twice",
  state: "reviewed",
  state_display: "Reviewed",
  workflow_name: "dev",
  fields: {},
  totals: { cost_usd: 0, tokens_in: 0, tokens_out: 0, duration_s: 0, runs: 0 },
  created_at: "2026-12-13T09:00:00Z",
  updated_at: "2026-12-13T10:00:00Z",
};
const revision = (version: number) => ({
  name: "spec",
  type: "markdown",
  kind: "markdown",
  media_type: "text/markdown",
  version,
  digest: `sha256:${String(version).repeat(64)}`,
  size: 42,
  produced_by: { run_id: "r1", stage: "refine", attempt: 1, agent: "analyst", agent_version: 3 },
  created_at: "2026-12-13T10:00:00Z",
});

/** One ticket at version 2 of its output, and the copy the person shares, once they do. */
async function serve(page: Page) {
  const versions = [1, 2];
  let shared: { published: number; version: number } | null = null;
  const asked: { what: string; body: unknown }[] = [];
  const meta = { has_more: false, next_cursor: null };
  const source = () => ({
    output: "spec",
    readable: true,
    work_item_id: "w1",
    key: ITEM.tracker_key,
    title: ITEM.title,
    project: "billing-api",
    latest_version: versions.at(-1),
    version: shared?.published ?? null,
    published_version: shared?.published ?? null,
    suspended: false,
  });
  const head = () => ({
    id: "a9",
    access: "owner",
    org: "acme",
    name: "spec",
    title: "spec",
    layout: "document",
    origin: "work-item:w1",
    origin_exists: false,
    kept: true,
    kept_at: "2026-12-13T11:00:00Z",
    // The copy's own numbers: never shown for the ticket's.
    version: shared?.version ?? 1,
    type: "markdown",
    media_type: "text/markdown",
    size: 42,
    restricted: false,
    shared: shared !== null,
    published_version: shared?.version ?? null,
    published_at: "2026-12-13T12:00:00Z",
    created_at: "2026-12-13T11:00:00Z",
    updated_at: "2026-12-13T11:00:00Z",
    source: source(),
  });
  const grants = () => ({
    sharing: "all",
    published_version: shared?.version ?? null,
    published_at: shared ? "2026-12-13T12:00:00Z" : null,
    grants: shared ? [{ id: "g1", subject_type: "user", subject: "u2", display: "Lea Martin", role: "viewer", created_by: "u1", created_at: "2026-12-13T12:00:00Z" }] : [],
  });
  await page.route(
    (url) => url.pathname.startsWith("/api/v1/"),
    (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname.replace("/api/v1", "");
      const post = request.method() === "POST";
      if (post && /\/(share|publish)$/.test(path)) asked.push({ what: path, body: request.postDataJSON() });
      // Of `acme`, which is not the organisation the console opens on: its members are the ones offered.
      if (path === "/orgs/acme/members") return route.fulfill({ json: { items: [{ user_id: "u2", email: "lea@acme.test", role: "org_member" }], meta } });
      if (path === "/work-items/w1") return route.fulfill({ json: ITEM });
      if (path === "/work-items/w1/artifacts")
        return route.fulfill({ json: { items: versions.map(revision), meta, org: "acme", my_shares: shared ? [{ output: "spec", artifact_id: "a9", published_version: shared.published, suspended: false }] : [] } });
      if (path.startsWith("/work-items/w1/artifacts/") && path.endsWith("/content")) return route.fulfill({ body: "# Refunds\n\nOnce.", headers: { "Content-Type": "text/markdown; charset=utf-8" } });
      if (path === "/work-items/w1/artifacts/spec/share" && post) {
        shared = { published: request.postDataJSON().version, version: 1 };
        return route.fulfill({ status: 201, json: { artifact: head(), grants: grants() } });
      }
      if (/^\/work-items\/w1\/(timeline|runs)$/.test(path)) return route.fulfill({ json: { items: [], meta } });
      if (path === "/me/artifacts") return route.fulfill({ json: { items: shared ? [head()] : [], meta } });
      if (path === "/artifacts/a9") return route.fulfill({ json: { ...head(), versions: { items: [{ ...revision(1), version: head().version }], meta } } });
      if (path === "/artifacts/a9/grants") return route.fulfill({ json: grants() });
      if (path === "/artifacts/a9/publish" && post) {
        shared = { published: request.postDataJSON().source_version, version: 2 };
        return route.fulfill({ json: head() });
      }
      if (path.startsWith("/artifacts/a9/versions/")) return route.fulfill({ body: "# Refunds\n\nOnce.", headers: { "Content-Type": "text/markdown; charset=utf-8" } });
      return route.fallback();
    },
  );
  return { asked, versions };
}

test("an output is shared from its ticket, a later version is published, and the copy leads back to the ticket", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { asked, versions } = await serve(page);
  await page.goto("/p/billing-api/items/w1");
  const share = page.getByTestId("share-output");
  await expect(share.getByTestId("output-shared-state")).toHaveText("Only people who read the ticket read it.");
  await share.getByRole("button", { name: "Share" }).click();

  const dialog = page.getByRole("dialog", { name: "Share spec" });
  await expect(dialog.getByTestId("share-reads")).toHaveText("The people you share it with will read version 2.");
  await expect(dialog.getByText(/is told that it comes from a ticket: not which one, nor its project/)).toBeVisible();
  await dialog.getByRole("combobox", { name: "Member" }).fill("lea@acme.test");
  await dialog.getByRole("option", { name: "lea@acme.test" }).click();
  await dialog.getByRole("button", { name: "Share", exact: true }).click();
  await expect(dialog.getByTestId("share-grants")).toContainText("Lea Martin");
  expect(asked).toEqual([{ what: "/work-items/w1/artifacts/spec/share", body: { subject_type: "user", subject: "u2", version: 2, confirm_restricted: false, role: "viewer" } }]);
  await page.keyboard.press("Escape");
  await expect(share.getByTestId("output-shared-state")).toHaveText("You share it: its readers see version 2.");

  // The ticket writes two versions more: its readers still see version 2, until the person publishes.
  versions.push(3, 4);
  await page.reload();
  await expect(share.getByTestId("output-shared-state")).toHaveText("You share it: its readers see version 2, the ticket is at version 4.");
  await share.getByRole("button", { name: "Share" }).click();
  await expect(dialog.getByTestId("share-publish")).toContainText("Readers see version 2, the ticket is at version 4.");
  await dialog.getByRole("button", { name: "Publish version 4" }).click();
  await expect(dialog.getByTestId("share-publish")).toHaveCount(0);
  await expect(dialog.getByTestId("share-reads")).toContainText("Its readers read version 4");
  expect(asked.at(-1)).toEqual({ what: "/artifacts/a9/publish", body: { source_version: 4, confirm_restricted: false } });
  await page.keyboard.press("Escape");

  // Among the person's own artifacts, with the way back.
  await page.goto("/artifacts");
  const row = page.getByRole("table", { name: "Artifacts you kept" }).getByTestId("artifact-a9");
  await expect(row.getByRole("link", { name: "Open ticket PAY-42" })).toBeVisible();
  await row.getByRole("button", { name: "Open spec" }).click();
  const panel = page.getByRole("complementary", { name: "Preview of spec" });
  await expect(panel.getByTestId("copied-from")).toContainText("Copied from spec, version 4, of a ticket.");
  await panel.getByRole("link", { name: "Open ticket PAY-42" }).click();
  await expect(page).toHaveURL(/\/p\/billing-api\/items\/w1$/);
});

test("on a phone, the dialog opened from a ticket stays inside the screen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await serve(page);
  await page.goto("/p/billing-api/items/w1");
  await page.getByTestId("share-output").getByRole("button", { name: "Share" }).click();
  const dialog = page.getByRole("dialog", { name: "Share spec" });
  await expect(dialog.getByTestId("share-form")).toBeVisible();
  const box = (await dialog.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
});

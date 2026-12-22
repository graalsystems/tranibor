import { expect, test } from "@playwright/test";

/**
 * The setup procedure over every "add" form (S39-23b, ADR 0067; the console's side panel since S91-36, beside the form it explains
 * from 1024 px since S91-37), on the console's mock API,
 * which serves the real procedure files rendered with an example address. Not the live API.
 */
test("declaring a SharePoint connector opens its procedure over the page, at the first section", async ({ page }) => {
  await page.goto("/connectors/installed/new");
  const type = page.locator("label:has(span:text-is('Type')) select");
  const name = page.getByPlaceholder("entra-acme");
  const before = await name.boundingBox();
  await type.selectOption("documents/sharepoint");
  const panel = page.getByTestId("procedure-panel");
  await expect(panel.getByRole("heading", { level: 2 })).toHaveText("Connect SharePoint and OneDrive");
  await expect(panel.getByRole("heading", { level: 3 }).first()).toHaveText("Before you start");
  await expect(panel.getByTestId("procedure-section-permissions")).toContainText("Sites.Selected");
  // The page does not move: the form stays where it was (its first column did not shift), and only narrows to keep its
  // fields beside the panel (S91-37).
  const after = await name.boundingBox();
  expect(before && after && after.x === before.x && after.y === before.y).toBe(true);
  await expect(page.getByRole("button", { name: "Declare" })).toBeVisible();
  // A click in the form it explains leaves it open (S91-37); Close closes it, and its button reopens it.
  await page.getByPlaceholder("entra-acme").click();
  await expect(panel).toBeVisible();
  await panel.getByTestId("procedure-close").click();
  await expect(panel).toHaveCount(0);
  // The button sits in the declare form (each connector already declared has its own, on its page).
  await page.locator("form", { has: page.getByPlaceholder("entra-acme") }).getByRole("button", { name: "How to set this up" }).click();
  await expect(page.getByTestId("procedure-panel")).toBeVisible();
});

test("choosing Entra ID shows what to grant, and what stays unproven", async ({ page }) => {
  await page.goto("/connectors/installed/new");
  await page.locator("label:has(span:text-is('Type')) select").selectOption("identity/entra");
  const panel = page.getByTestId("procedure-panel");
  await expect(panel.getByRole("heading", { level: 2 })).toContainText("Entra");
  await expect(panel.getByTestId("procedure-section-permissions")).toContainText("administrative unit");
  await expect(panel.getByTestId("procedure-section-permissions")).toContainText("Not proven");
});

test("adding a Confluence source opens its procedure, and the connector's is one click away", async ({ page }) => {
  // The sources have a tab of their own (OR-1222-knowledge-page).
  await page.goto("/knowledge/architecture-framework?tab=sources");
  // The sources come first; the form opens from its button, on a kind the organisation can sync.
  await page.getByRole("button", { name: "Add a source" }).click();
  await page.getByLabel("source kind").selectOption("confluence");
  const panel = page.getByTestId("procedure-panel");
  await expect(panel.getByRole("heading", { level: 2 })).toHaveText("Add a Confluence space or page tree to a knowledge base");
  await page.getByRole("button", { name: "Set up the connector" }).click();
  await expect(panel.getByRole("heading", { level: 2 })).toHaveText("Connect Confluence Cloud");
  await expect(panel.getByTestId("procedure-section-in_choregos")).toContainText("cloud_id");
});

for (const width of [1024, 1280, 1440]) {
  test(`at ${width} px the form stays beside its procedure: every field in reach, and typing keeps the procedure open (S91-37)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/connectors/installed/new");
    await page.locator("label:has(span:text-is('Type')) select").selectOption("documents/sharepoint");
    const panel = page.getByTestId("procedure-panel");
    await expect(panel).toBeVisible();
    const form = page.locator("form:has([data-testid=procedure-open])");
    // Measured at 1280 px before: the Type, client id and a field of the second column were under the panel.
    const covered = await form.evaluate((f) => {
      const panelBox = document.querySelector('[data-testid="procedure-panel"]')!;
      return Array.from(f.querySelectorAll("input, select, textarea, button"))
        .filter((el) => {
          const r = el.getBoundingClientRect();
          if (!r.width || r.bottom < 48 || r.top > window.innerHeight) return false;
          return panelBox.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
        })
        .map((el) => el.getAttribute("aria-label") ?? el.getAttribute("name") ?? el.tagName);
    });
    expect(covered).toEqual([]);
    await page.getByPlaceholder("entra-acme").fill("sharepoint-acme");
    await expect(panel).toBeVisible();
    // A press outside the form still closes it.
    await page.getByRole("heading", { name: "Add a connector" }).click();
    await expect(panel).toBeHidden();
  });
}

test("at 390 px the panel takes the width under the top bar and nothing scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("/connectors/installed/new");
  await page.locator("label:has(span:text-is('Type')) select").selectOption("documents/sharepoint");
  const panel = page.getByTestId("procedure-panel");
  await expect(panel).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  const box = await panel.boundingBox();
  expect(box && box.x >= 0 && box.x + box.width <= 390 + 1).toBe(true);
});

test("a new remote agent opens the A2A procedure and switches to Rovo's on Atlassian's card (batch 4)", async ({ page }) => {
  await page.goto("/agents/new/remote");
  const panel = page.getByTestId("procedure-panel");
  await expect(panel.getByRole("heading", { level: 2 })).toHaveText("Add a remote agent (A2A)");
  await expect(page.getByTestId("procedure-value-oauth_callback:remote")).toContainText("/api/v1/remote-credentials/oauth/callback");
  await page.getByLabel(/Card URL/).fill("https://a2a.atlassian.com/.well-known/agent.json");
  await expect(panel.getByRole("heading", { level: 2 })).toHaveText("Add Atlassian Rovo as a remote agent");
  await expect(panel).toContainText("work-in-confluence");
});

import { expect, test } from "@playwright/test";

/**
 * No page scrolls sideways (S23-01). On 10/08, ALL the console's pages overflowed below
 * 1280 px — the header did not fold (1091 px wide in a 390 px window) — and the findings page
 * overflowed even at 1280. Three causes, three guards: the header folded behind "menu", the
 * tables that scroll inside their box, and the `sr-only` texts that no longer escape a
 * scrolling container (`globals.css`).
 */
const PAGES = [
  "/",
  "/projects",
  "/p/billing-api",
  "/p/billing-api/board",
  "/p/billing-api/findings",
  "/p/billing-api/memory",
  "/memories",
  "/memories/security-lessons",
  "/p/billing-api/workflows",
  "/p/billing-api/workflows/default-simple/steps",
  "/p/billing-api/workflows/default-simple",
  "/p/billing-api/workflows/default-simple/yaml",
  "/p/billing-api/workflows/default-simple/history",
  "/p/billing-api/workflows/release-full",
  "/p/billing-api/workflows/dev-complex/steps",
  "/p/billing-api/workflows/dev-complex",
  "/p/billing-api/agents",
  "/p/billing-api/actions",
  "/p/billing-api/actions/act-poste",
  "/p/billing-api/integrations",
  "/p/billing-api/settings",
  "/p/billing-api/settings/general",
  "/p/billing-api/settings/connections",
  "/p/billing-api/settings/agents",
  "/p/billing-api/settings/security",
  "/p/billing-api/settings/people",
  "/p/billing-api/settings/danger",
  "/p/dev/settings",
  "/p/billing-api/items/w1",
  "/code",
  "/admin/remote-agents",
  "/agents/new/remote",
  "/agents/rovo",
  "/p/billing-api/runs/r-remote",
  "/p/billing-api/items/w2",
  "/p/billing-api/runs/r3",
  "/inbox",
  "/agents",
  "/agents?tag=madr",
  "/agents/new",
  "/agents/onboarding-coordinator",
  "/agents/architect?tab=definition",
  "/agents/architect?tab=definition&edit=1",
  "/agents/architect?tab=history&compare=1..3",
  "/agents/onboarding-coordinator?tab=lifecycle",
  "/skills",
  "/skills/library",
  // The person's and a project's skills, writing one, one to read and one request to decide (S109-10).
  "/skills?scope=mine",
  "/skills?scope=project&project=billing-api",
  "/skills/own/new",
  "/skills/own/own-notes",
  "/skills/requests/share-1",
  "/costs",
  "/activity",
  // What the person kept of what Ask wrote (S95-04).
  "/artifacts",
  // What is shared with them, an artifact's own page as a reader reads it and as its owner does (S95-07).
  "/artifacts?tab=shared",
  "/artifacts/a-onboarding-guide",
  "/artifacts/a-release-notes",
  "/skills/onboarding-procedure",
  "/integrations",
  "/integrations/claude-code",
  "/account",
  "/admin",
  "/admin/settings",
  "/admin/models/requests",
  "/admin/policy-ceiling",
  "/connectors/installed",
  "/connectors/mcp-servers",
  "/connectors/types",
  "/library/plugins",
  "/library/plugins/servicenow",
  "/library/plugins/hello",
  "/admin/egress",
  "/admin/egress/activity",
  "/admin/egress/settings",
  "/admin/outposts",
  "/admin/outposts/factory-floor",
  "/admin/members",
  "/admin/members/u3",
  "/admin/usage",
  "/admin/usage?scope=platform",
  "/admin/audit",
  "/admin/audit/01a25b4d-a11c-7614-b87a-69fc671160de",
  "/admin/platform",
  "/admin/data-retention",
  "/admin/edition",
  "/admin/identity",
  "/projects/new",
  "/login",
  // The pages of an app (ADR 0391), as the demo's "Field desk" serves them (S112-30).
  "/a/acme/north-workshop/join#demo-invitation-token-000000",
  "/a/acme/north-workshop/sign-in",
  "/a/acme/north-workshop/s/reminders",
  "/a/acme/north-workshop/account",
];

for (const width of [360, 390, 768, 1024, 1280]) {
  test(`no page scrolls sideways at ${width} px`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width, height: 900 });
    const overflowing: string[] = [];
    for (const path of PAGES) {
      await page.goto(path);
      await page.waitForLoadState("networkidle");
      await page.evaluate(() => document.fonts.ready);
      const pageWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      if (pageWidth > width) overflowing.push(`${path}: ${pageWidth} px`);
    }
    expect(overflowing).toEqual([]);
  });
}

// An organisation chooses its product's name, up to 40 characters: the bar cuts it rather than widen the page.
for (const [width, locale] of [
  [360, "en"],
  [390, "en"],
  [390, "fr"],
] as const) {
  test(`a long product name is cut in the header, at ${width} px in ${locale}`, async ({ page, context, baseURL }) => {
    const url = baseURL ?? "http://127.0.0.1:3000";
    await context.addCookies([
      { name: "tranibor_org", value: "square-co", url },
      { name: "tranibor.locale", value: locale, url },
    ]);
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/projects");
    await expect(page.locator("html")).toHaveAttribute("lang", locale);
    const name = page.getByRole("banner").getByTitle("Square Agentic Platform Company").locator("visible=true");
    await expect(name).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    // Cut, not squeezed out: enough of it is left to tell which console this is.
    expect(await name.evaluate((e) => e.clientWidth < e.scrollWidth && e.clientWidth >= 48)).toBe(true);
    const menu = await page.getByRole("banner").locator("button[aria-controls=menu-principal]").boundingBox();
    expect(menu!.x + menu!.width).toBeLessThanOrEqual(width);
  });
}

test("below 1280 px, the navigation folds behind \"menu\", and opens from it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("/projects");
  const navigation = page.getByRole("navigation", { name: "Main navigation" });
  await expect(navigation.getByRole("link", { name: "Skills" })).toBeHidden();
  const menu = navigation.getByRole("button", { name: "Menu" });
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  // A touch target at least 44 px tall.
  expect((await menu.boundingBox())?.height).toBeGreaterThanOrEqual(44);

  await menu.click();
  await expect(menu).toHaveAttribute("aria-expanded", "true");
  await expect(navigation.getByRole("link", { name: "Projects", exact: true })).toHaveAttribute("aria-current", "page");
  await expect(navigation.getByRole("button", { name: "Sign out" })).toBeVisible();
  // Escape closes it, and gives the focus back to the button.
  await page.keyboard.press("Escape");
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(menu).toBeFocused();

  // Following a link closes the menu.
  await menu.click();
  await navigation.getByRole("link", { name: "Skills" }).click();
  await expect(page).toHaveURL(/\/skills$/);
  await expect(menu).toHaveAttribute("aria-expanded", "false");
});

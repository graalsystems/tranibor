import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

/** Agent tags on mocks (S40-10): filter chips write the address, the page's top block edits the tags. */
test("a tag chip filters the registry and writes the address", async ({ page }) => {
  await page.goto("/agents");
  await expect(page.getByTestId("agent-developer")).toBeVisible();
  // The registry is paged by the server (ADR 0206): a chip no longer counts the agents it would keep.
  await page.getByTestId("tag-filter").getByRole("button", { name: "madr", exact: true }).click();
  await expect(page).toHaveURL(/\/agents\?tag=madr$/);
  await expect(page.getByTestId("agent-architect")).toBeVisible();
  await expect(page.getByTestId("agent-developer")).toHaveCount(0);
  // a filtered list is a link
  await page.reload();
  await expect(page.getByTestId("agent-architect")).toBeVisible();
  await expect(page.getByTestId("agent-onboarding-coordinator")).toHaveCount(0);
});

test("the agent's page shows its tags and edits them without publishing a version", async ({ page }) => {
  // The description and the tags are said once, in the page's top block, and edited there (OR-1204-06).
  await page.goto("/agents/architect");
  const top = page.getByTestId("agent-top");
  await expect(top.getByRole("list", { name: "Tags" }).getByRole("link", { name: "madr" })).toBeVisible();
  await top.getByRole("button", { name: "Edit details" }).click();
  const input = top.getByRole("combobox", { name: "Tags" });
  await input.fill("ADR");
  await input.press("Enter");
  await top.getByRole("button", { name: "Save details" }).click();
  const tags = top.getByRole("list", { name: "Tags" });
  await expect(tags.getByRole("link", { name: "madr", exact: true })).toBeVisible();
  // the new tag is a link in the header: it opens the registry filtered by it (the mock lives in memory)
  await tags.getByRole("link", { name: "adr", exact: true }).click();
  await expect(page).toHaveURL(/\/agents\?tag=adr$/);
  await expect(page.getByTestId("agent-architect")).toBeVisible();
  await expect(page.getByTestId("agent-developer")).toHaveCount(0);
});

test("the filtered registry has no accessibility violation", async ({ page }) => {
  await page.goto("/agents?tag=madr");
  await expect(page.getByTestId("agent-architect")).toBeVisible();
  const result = await new AxeBuilder({ page }).analyze();
  expect(result.violations).toEqual([]);
});

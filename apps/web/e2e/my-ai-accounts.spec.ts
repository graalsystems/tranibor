import { expect, test } from "@playwright/test";

/**
 * My AI accounts (ADR 0303), on the mock API: a person connects their Claude subscription, names the projects it
 * serves and what follows when it stops, and the administrator says which projects personal accounts may serve.
 */
test("a person connects their Claude subscription and says where it serves", async ({ page }) => {
  await page.goto("/account");
  const card = page.locator("#lent-subscription");
  await expect(card.getByText("Not connected")).toBeVisible();
  await card.getByLabel("Token of your Claude subscription").fill("sk-ant-oat01-" + "x".repeat(40)); // gitleaks:allow
  await card.getByRole("button", { name: "Connect" }).click();
  await expect(card.getByText(/^Connected since/)).toBeVisible();
  await expect(card.getByText(/^Checking: Claude is asked for one word/)).toBeVisible();
  await expect(card.getByText(/^It works: Claude answered on/)).toBeVisible();
  await expect(card.getByRole("button", { name: "Check" })).toBeEnabled();
  await expect(card.getByText(/^Not used in Checkout web/)).toBeVisible();

  await expect(card.getByRole("meter", { name: "Week, all models" })).toHaveAttribute("aria-valuenow", "62");
  await expect(card.getByText(/^Your runs here in the last 7 days: 9, and answers in Ask: 24\./)).toBeVisible();
  await expect(card.getByText(/^Your reserve is reached/)).toHaveCount(0);

  await card.getByLabel("My personal space and the projects I choose").check();
  const save = card.getByRole("button", { name: "Save the choice" });
  await expect(save).toBeDisabled();
  await card.getByLabel("Projects", { exact: true }).fill("billing");
  await page.getByRole("option", { name: /billing-api/i }).click();
  await card.getByLabel(/^When it stops answering/).selectOption("organisation");
  await card.getByLabel(/^Keep for myself/).selectOption("50");
  await card.getByLabel("Also answer my questions in Ask").check();
  await save.click();
  await expect(card.getByText(/^Your reserve is reached/)).toBeVisible();
  await expect(card.getByText("Saved. It applies to the runs and answers that start from now on.")).toBeVisible();

  const choice = await page.evaluate(
    () =>
      ((window as unknown as { __mockWrites?: { method: string; path: string; body: unknown }[] }).__mockWrites ?? [])
        .filter((w) => w.method === "PATCH" && w.path.startsWith("/me/lent-subscriptions/"))
        .at(-1)?.body,
  );
  expect(choice).toEqual({
    serves: "projects",
    projects: ["billing-api"],
    on_stop: "organisation",
    reserve_percent: 50,
    ask: true,
  });
  if (process.env.SHOTS) await card.screenshot({ path: `${process.env.SHOTS}/account.png` });
});

test("an administrator lets personal AI accounts serve projects", async ({ page }) => {
  await page.goto("/admin");
  const card = page.getByTestId("org-personal-ai-accounts");
  await card.getByLabel("Personal accounts in projects").selectOption("every_project");
  await expect(card.getByText(/with no masking of secrets or personal data.* only their tokens are counted, no money/)).toBeVisible();
  await card.getByRole("button", { name: "Save personal accounts" }).click();
  await expect(card.getByText("Personal accounts saved")).toBeVisible();
  if (process.env.SHOTS) await card.screenshot({ path: `${process.env.SHOTS}/admin.png` });
});

import { expect, test, type Page } from "@playwright/test";

function collectErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  return errors;
}

/** The agent's own guardrails (owner review of 2026-12-05), on the mock API: onboarding-coordinator v2 carries them. */
test("the Composition card says the agent's own guardrails and links to the Guardrails tab", async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 2 });
  const page = await context.newPage();
  const errors = collectErrors(page);
  await page.goto("/agents/onboarding-coordinator");
  const section = page.getByTestId("composition-guardrails");
  await expect(section).toBeVisible();
  await expect(section.getByTestId("composition-guardrails-none")).toHaveCount(0);
  await expect(section.getByTestId("composition-guardrails-rules")).toBeVisible();
  await expect(section.getByTestId("composition-guardrails-default")).toBeVisible();
  await expect(section.getByTestId("composition-guardrails-content")).toContainText("block");
  await expect(section.getByTestId("composition-guardrails-network")).toContainText("pypi.org");
  const dir = process.env.GUARDRAILS_SHOT_DIR;
  if (dir) await page.getByTestId("agent-composition").screenshot({ path: `${dir}/composition.png` });
  await section.getByTestId("composition-guardrails-link").click();
  await expect(page).toHaveURL(/[?&]tab=guardrails/);
  await expect(page.getByTestId("agent-guardrails")).toBeVisible();
  expect(errors).toEqual([]);
  await context.close();
});

test("the Guardrails tab shows the agent's own rules, then only what the organisation and a project add", async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1100 }, deviceScaleFactor: 2 });
  const page = await context.newPage();
  const errors = collectErrors(page);
  await page.goto("/agents/onboarding-coordinator?tab=guardrails");
  const own = page.getByTestId("own-guardrails");
  await expect(own).toBeVisible();
  await expect(page.getByTestId("own-guardrails-none")).toHaveCount(0);
  await expect(own.getByTestId("level-agent").first()).toBeVisible();
  await expect(own).toContainText("rm -rf");
  await expect(own.getByTestId("own-guardrails-content")).toContainText("Masked (email)");
  const added = page.getByTestId("access-guardrails");
  await expect(added).toBeVisible();
  await expect(added.getByTestId("level-ceiling").first()).toBeVisible();
  await expect(added.getByTestId("level-project").first()).toBeVisible();
  await expect(added.getByTestId("level-agent")).toHaveCount(0);
  // One row per kind of call and level: the project's refused commands are one row.
  const commands = added.getByTestId("group-deny").getByTestId("rule-row").filter({ hasText: "Shell commands" });
  await expect(commands).toHaveCount(1);
  await expect(commands.getByTestId("rule-target")).toHaveText(["terraform apply*", "kubectl", "git push --force", "sudo"]);
  await expect(added.getByTestId("rule-sentence").first()).toBeHidden();
  await expect(added.getByTestId("try-call")).toBeHidden();
  await added.getByText("Try a call").click();
  await expect(added.getByTestId("try-call")).toBeVisible();
  const dir = process.env.GUARDRAILS_SHOT_DIR;
  if (dir) await page.screenshot({ path: `${dir}/guardrails-tab.png`, fullPage: true });
  expect(errors).toEqual([]);
  await context.close();
});

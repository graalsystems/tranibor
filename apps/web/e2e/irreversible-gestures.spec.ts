import { expect, test, type Page } from "@playwright/test";

/**
 * A gesture that cannot be undone is confirmed in the page, before it leaves (S23-07). The second pass
 * of 8 Oct: revoking a token, stopping a ticket, rerunning a paid step, changing a role (one's
 * own included) or loosening an operation's policy left at the first click or at the first
 * change of a list; the trains went through `confirm()` and `prompt()`.
 */
function sansDialogueNatif(page: Page) {
  const dialogues: string[] = [];
  page.on("dialog", (dialogue) => {
    dialogues.push(dialogue.message());
    void dialogue.dismiss();
  });
  return dialogues;
}

test("revoking a token is confirmed; Escape cancels and gives back the focus", async ({ page }) => {
  await page.goto("/account");
  const tokens = page.getByTestId("confirmation");
  // Revoking is a gesture on the ticked tokens of the table since OR-1204A-account-lists (ADR 0265).
  const table = page.getByRole("table", { name: "Your access tokens" });
  await table.getByRole("checkbox", { name: "Select this row" }).first().check();
  const revoke = page.getByRole("button", { name: "Revoke", exact: true });
  await revoke.click();
  await expect(tokens).toContainText("a token does not come back");
  await expect(tokens.getByRole("button", { name: /^Revoke / })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(tokens).toHaveCount(0);
  await expect(revoke).toBeFocused();
});

test("stopping a ticket and rerunning a step are confirmed", async ({ page }) => {
  await page.goto("/p/billing-api/items/w1");
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(page.getByTestId("confirmation")).toContainText("it does not resume");
  await page.getByRole("button", { name: "Cancel" }).click();

  await page.goto("/p/billing-api/runs/r3");
  await page.getByRole("button", { name: "Replay the stage" }).click();
  await expect(page.getByTestId("confirmation")).toContainText("billed like this one");
  await page.getByTestId("confirmation").getByRole("button", { name: "Replay the stage" }).click();
  await expect(page.getByRole("status")).toContainText("Replay asked");
});

test("a train is approved and abandoned in the page, abandoning requires a reason", async ({ page }) => {
  const dialogues = sansDialogueNatif(page);
  await page.goto("/p/billing-api/trains");
  await page.getByRole("button", { name: "Abort" }).click();
  const confirmation = page.getByTestId("confirmation");
  await expect(confirmation).toContainText("Abort batch R-43?");
  const abandon = confirmation.getByRole("button", { name: "Abort R-43" });
  await expect(abandon).toBeDisabled();
  await confirmation.getByLabel(/Why/).fill("the refund migration is not reversible");
  await expect(abandon).toBeEnabled();
  await confirmation.getByRole("button", { name: "Cancel" }).click();

  // Approving is a gesture on the ticked batches of the history's table (OR-1204A-project-trains).
  await page.getByRole("row", { name: /R-43/ }).getByRole("checkbox").check();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(confirmation).toContainText("R-43 (prod");
  await confirmation.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(confirmation).toHaveCount(0);
  expect(dialogues).toEqual([]);
});

test("changing a role leaves only once confirmed", async ({ page }) => {
  // A member's organisation role is changed from their page since OR-1204-14 (the list is read-only).
  await page.goto("/admin/members/u3");
  const role = page.getByRole("combobox", { name: "Role of marc@acme.dev" });
  const avant = await role.inputValue();
  await role.selectOption("viewer" === avant ? "contributor" : "viewer");
  await expect(page.getByTestId("confirmation")).toBeVisible();
  await page.getByTestId("confirmation").getByRole("button", { name: "Cancel" }).click();
  await expect(role).toHaveValue(avant);
});

test("loosening an operation's policy is confirmed, tightening it is not", async ({ page }) => {
  // Every tool's policy is on the connector's own page (OR-1204-22).
  await page.goto("/connectors/installed/entra-acme");
  const policy = page.getByRole("radiogroup", { name: "Policy of create_account" });
  await policy.getByText("Allowed", { exact: true }).click();
  const confirmation = page.getByTestId("confirmation");
  await expect(confirmation).toContainText("Loosen create_account to allowed?");
  await expect(confirmation).toContainText("agents run it without asking anyone");
  await confirmation.getByRole("button", { name: "Cancel" }).click();
  await expect(policy.getByRole("radio", { name: "Approval" })).toBeChecked();
  await policy.getByText("Forbidden", { exact: true }).click();
  await expect(confirmation).toHaveCount(0);
});

test("unpinning an agent says what is lost", async ({ page }) => {
  await page.goto("/p/billing-api/agents");
  // Unpinning acts on the ticked pins of the table since OR-1204A-project-agents.
  await page.getByTestId("pins").getByRole("checkbox", { name: "Select this row" }).first().check();
  await page.getByRole("button", { name: "Unpin", exact: true }).click();
  await expect(page.getByTestId("confirmation")).toContainText("Their workflows run their production version from now on");
});

import { expect, test } from "@playwright/test";

/**
 * Route requests, choose the default, deactivate a workflow (S23-13): the API knew how, the
 * console could only say so. The demo keeps these changes for the time of the page.
 */
test("routing rules are changed in a draft and saved in one gesture", async ({ page }) => {
  await page.goto("/p/billing-api/workflows");
  const rules = page.getByRole("list", { name: "Routing rules" });
  await expect(rules.getByRole("listitem")).toHaveCount(1);
  await expect(rules).toContainText("labelled incident → hotfix");

  const form = page.getByRole("form", { name: "New routing rule" });
  const add = form.getByRole("button", { name: "Add the rule" });
  await expect(add).toBeDisabled();
  await expect(add).toHaveAccessibleDescription("A rule needs a label or a type");
  await form.getByLabel("Of type").fill("Bug");
  await form.getByLabel("Goes to").selectOption("hotfix");
  await add.click();
  await expect(rules.getByRole("listitem")).toHaveCount(2);
  await expect(page.getByText("The routing has unsaved changes")).toBeVisible();
  // Order matters: the first rule that matches wins.
  await page.getByRole("button", { name: "Up rule 2" }).click();
  await expect(rules.getByRole("listitem").first()).toContainText("of type Bug → hotfix");
  await page.getByRole("button", { name: "Save the routing" }).click();
  await expect(page.getByRole("status")).toContainText("Routing saved");
  await expect(page.getByRole("row").filter({ has: page.getByTestId("workflow-row-hotfix") })).toContainText(
    "of type Bug; labelled incident",
  );
});

test("a routing rule is edited in place, labels_all included", async ({ page }) => {
  await page.goto("/p/billing-api/workflows");
  const rules = page.getByRole("list", { name: "Routing rules" });
  await page.getByRole("button", { name: "Edit rule 1" }).click();
  const form = page.getByRole("form", { name: "Edit routing rule 1" });
  await expect(form.getByLabel("Labelled (any of)")).toHaveValue("incident");
  await form.getByLabel("Labelled (all of)").fill("customer");
  await form.getByRole("button", { name: "Update rule 1" }).click();
  await expect(rules.getByRole("listitem")).toHaveCount(1);
  await expect(rules).toContainText("labelled incident, labelled customer → hotfix");
  await page.getByRole("button", { name: "Save the routing" }).click();
  await expect(page.getByRole("status")).toContainText("Routing saved");
});

test("a small model routes what no rule claims, and the routing can be tried (ADR 0116)", async ({ page }) => {
  await page.goto("/p/billing-api/workflows");
  await page.getByLabel("Strategy").selectOption("rules_then_llm");
  await page.getByLabel("Routing hint for hotfix").fill("outage in production");
  await page.getByRole("button", { name: "Save the routing" }).click();
  await expect(page.getByRole("status").first()).toContainText("Routing saved");

  const tryIt = page.getByRole("form", { name: "Try the routing" });
  await tryIt.getByLabel("Title").fill("Checkout outage since 9am");
  await tryIt.getByRole("button", { name: "Try" }).click();
  await expect(page.getByTestId("routing-preview")).toContainText("hotfix (chosen by the model)");
  await tryIt.getByLabel("Labels").fill("incident");
  await tryIt.getByRole("button", { name: "Try" }).click();
  await expect(page.getByTestId("routing-preview")).toContainText("hotfix (by a rule): routing rule 1");
});

test("the default is chosen, and a workflow with neither rule nor default is deactivated", async ({ page }) => {
  await page.goto("/p/billing-api/workflows");
  // The workflows are the console's table since OR-1204A-project-workflows: gestures act on the ticked rows.
  const row = (name: string) => page.getByRole("row").filter({ has: page.getByTestId(`workflow-row-${name}`) });
  const confirmation = page.getByTestId("confirmation");
  // hotfix is the target of a rule: Deactivate is refused for it.
  await row("hotfix").getByRole("checkbox").check();
  await expect(page.getByRole("button", { name: "Deactivate", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Make default", exact: true }).click();
  await expect(confirmation).toContainText("tickets already running stay where they are");
  await confirmation.getByRole("button", { name: "Make default" }).click();
  await expect(row("hotfix").getByText("Default", { exact: true })).toBeVisible();
  // The table clears its ticks once the gesture has finished, which may come after the refreshed rows:
  // a tick placed before that is wiped (#2909), so wait for hotfix to be unticked.
  await expect(row("hotfix").getByRole("checkbox")).not.toBeChecked();

  // default-simple is neither the default nor a target any more: it is deactivated, after confirmation.
  await row("default-simple").getByRole("checkbox").check();
  await expect(row("default-simple").getByRole("checkbox")).toBeChecked();
  await page.getByRole("button", { name: "Deactivate", exact: true }).click();
  await expect(confirmation).toContainText("their 2 open ticket(s) finish on their version");
  await confirmation.getByRole("button", { name: "Deactivate" }).click();
  await expect(page.getByTestId("workflow-row-default-simple")).toHaveCount(0);
});

test("a step is added from the process view, without going through the map (S23-13)", async ({ page }) => {
  await page.goto("/p/billing-api/workflows/default-simple/steps");
  const form = page.getByRole("form", { name: "New step" });
  await form.getByLabel("From").selectOption({ label: "Ready" });
  await form.getByRole("combobox", { name: /^To/ }).selectOption("(new)");
  await form.getByLabel("Name of the new state").fill("in_review");
  await form.getByRole("button", { name: "Add" }).click();
  // The gesture goes into the shared draft; what it writes is proven in a unit test (the demo only
  // simulates labels).
  await expect(page.getByTestId("draft")).toContainText("1 change not published yet");
});

test("a skill is attached to an agent in its new version (S23-13)", async ({ page }) => {
  await page.goto("/agents/onboarding-coordinator?tab=definition&edit=1");
  const skills = page.getByTestId("version-skills");
  await expect(skills).toContainText("onboarding-procedure@1");
  await skills.getByRole("button", { name: "Remove onboarding-procedure" }).click();
  await expect(skills).toContainText("None");
  await skills.getByLabel("Add a skill").selectOption("onboarding-procedure");
  await expect(skills.getByLabel("Version")).toHaveValue("");
  await skills.getByRole("button", { name: "Attach" }).click();
  await expect(skills).toContainText("onboarding-procedure (latest)");
  await page.getByLabel("What changed and why").fill("Follow the latest procedure");
  await page.getByRole("button", { name: /^Publish v\d+$/ }).click();
  await expect(page.getByRole("status")).toContainText("sent to testing");
  // The published version carries the skill, without a version: the latest, read at every run.
  await expect(page.getByTestId("definition-groups")).toContainText("onboarding-procedure");
  await expect(page.getByTestId("definition-groups")).not.toContainText("onboarding-procedure@1");
});

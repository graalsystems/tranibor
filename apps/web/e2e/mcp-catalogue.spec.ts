import { expect, test } from "@playwright/test";

/** S39-10d: browse the MCP catalogue, install an entry, land on the connector it created (ADR 0065). */

test("browse, filter, install and land on the connector", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/projects");
  await page.getByRole("navigation").getByRole("link", { name: "Connectors" }).first().click();
  await page.getByRole("navigation", { name: "Connectors" }).getByRole("link", { name: "MCP servers" }).click();
  await expect(page).toHaveURL(/\/connectors\/mcp-servers$/);
  await expect(page.getByTestId("catalogue-version")).toContainText(/Library \d{4}\.\d{2}\.\d+/);

  // The library opens on a reviewed row of featured servers, one governance link instead of the purpose box, and
  // compact cards: no stars, and the local processes are not listed until the operator's checkbox is ticked.
  await expect(page.getByRole("heading", { name: "Featured", level: 2 })).toBeVisible();
  await expect(page.getByTestId("featured-row").getByTestId("entry-notion")).toBeVisible();
  await expect(page.getByRole("link", { name: /How MCP servers are governed/ })).toBeVisible();
  await expect(page.getByTestId("catalogue-purpose")).toHaveCount(0);
  await expect(page.getByTestId("catalogue-grid")).not.toContainText(/stars/i);
  await expect(page.getByTestId("entry-playwright")).toHaveCount(0);

  // An OAuth server installs for each person's own sign-in (ADR 0261); a local process cannot be installed,
  // and the facets narrow the grid.
  await page.getByLabel("Search the library").fill("notion");
  const notion = page.getByTestId("entry-notion");
  await expect(notion).toContainText("Sign-in per person");
  await expect(notion.getByRole("button", { name: "Install" })).toBeEnabled();
  await page.getByLabel("Search the library").fill("playwright");
  await expect(page.getByTestId("entry-playwright")).toHaveCount(0);
  await page.getByLabel("Include servers your operator hosts").check();
  await expect(page.getByTestId("entry-playwright").getByRole("button", { name: "Install" })).toBeDisabled();
  await page.getByLabel("Include servers your operator hosts").uncheck();
  await page.getByLabel("Installable only").check();
  await expect(page.getByText("Nothing matches")).toBeVisible();
  await page.getByLabel("Search the library").fill("github");
  await expect(page.getByTestId("entry-github")).toBeVisible();

  // The drawer: a name and the organisation's token, typed once and sealed by the platform (S39-06e).
  await page.getByTestId("entry-github").getByRole("button", { name: "Install" }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toContainText("Install GitHub");
  // Both aids at this one gesture (S39-23 and S39-22): the setup procedure beside the form, and, because the
  // organisation has not opened the server's host, the network access modal before the install goes through.
  await expect(drawer.getByTestId("install-procedure")).toBeVisible();
  await drawer.getByLabel("token value").fill("ghp_typed_once");
  await drawer.getByRole("button", { name: "Install" }).click();
  const modal = page.getByTestId("egress-modal");
  await expect(modal).toBeVisible();
  await expect(modal.getByTestId("org-api.githubcopilot.com")).toHaveText("not allowed");
  await modal.getByRole("button", { name: "Allow and continue" }).click();
  await expect(modal).toBeHidden();

  // It lands on the connector's own page (OR-1204-22), which exists and offers its discovery.
  await expect(page).toHaveURL(/\/connectors\/installed\/github\?discovery=/);
  await expect(page.getByTestId("installed-from-catalogue")).toContainText("Installed github from the library");
  const card = page.getByTestId("connector-github");
  await expect(card).toBeVisible();
  await expect(card.getByRole("button", { name: "Discover" })).toBeVisible();

  // And the catalogue now says so: the card's one action reads "Installed".
  await page.getByRole("navigation", { name: "Connectors" }).getByRole("link", { name: "MCP servers" }).click();
  const github = page.getByTestId("entry-github");
  await expect(github.getByRole("button", { name: "Installed" })).toBeVisible();

  // Its detail drawer: who publishes it, where it calls, how it signs in, its tools; and the projects it is on in
  // (installed for selected projects, the default): in no project yet, then on for billing-api.
  await github.getByTestId("open-github").click();
  const detail = page.getByRole("dialog");
  await expect(detail).toContainText("About GitHub");
  await expect(detail).toContainText("api.githubcopilot.com");
  await expect(detail).toContainText("Bearer token");
  await expect(detail.getByTestId("tools-github")).toBeVisible();
  await expect(detail).toContainText("on in no project yet");
  await detail.getByRole("button", { name: "Projects…" }).click();
  await page.getByRole("dialog").getByLabel("billing-api").check();
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await github.getByTestId("open-github").click();
  await expect(page.getByRole("dialog")).toContainText("on in billing-api");
});

test("the detail drawer says when a hosted server last answered", async ({ page }) => {
  await page.goto("/connectors/mcp-servers");
  // The day changes with each weekly refresh: its shape is what holds. The never-probed case nulls
  // the date itself, in tests/mcp-catalogue.test.tsx, so no refresh can take it away.
  await page.getByLabel("Search the library").fill("attio");
  await page.getByTestId("open-attio").click();
  await expect(page.getByRole("dialog").getByTestId("mcp-probed-at")).toHaveText(/^Probed on \d{4}-\d{2}-\d{2}$/);
});

test("the old paths redirect to the Connectors space", async ({ page }) => {
  await page.goto("/admin/connectors");
  await expect(page).toHaveURL(/\/connectors\/installed$/);
  await expect(page.getByRole("navigation", { name: "Connectors" }).getByRole("link", { name: "Installed" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await page.goto("/library/connectors");
  await expect(page).toHaveURL(/\/connectors\/types$/);
  await page.goto("/admin/connectors/catalogue");
  await expect(page).toHaveURL(/\/connectors\/mcp-servers$/);
  await expect(page.getByRole("heading", { name: "MCP servers", level: 1 })).toBeVisible();
});

test("an old /catalogue/ link lands on the library, its query kept (S55-15)", async ({ page }) => {
  await page.goto("/catalogue/mcp-servers?from=bookmark");
  await expect(page).toHaveURL(/\/connectors\/mcp-servers\?from=bookmark$/);
  await expect(page.getByRole("heading", { name: "MCP servers", level: 1 })).toBeVisible();
  await page.goto("/skills/catalogue");
  await expect(page).toHaveURL(/\/skills\/library$/);
  await expect(page.getByRole("tab", { name: "Library" }).or(page.getByRole("link", { name: "Library", exact: true }))).toHaveAttribute("aria-current", "page");
});

test("a custom MCP server is probed, then shown before it is installed", async ({ page }) => {
  await page.goto("/connectors/mcp-servers");
  await page.getByRole("button", { name: "Add a custom server" }).click();
  const drawer = page.getByRole("dialog");
  await drawer.getByRole("textbox", { name: "The server's address" }).fill("https://mcp.acme.example/mcp");
  await drawer.getByRole("button", { name: "Check" }).click();
  await expect(drawer.getByTestId("custom-server-preview")).toBeVisible();
  await expect(drawer.getByRole("textbox", { name: "Connector name" })).not.toHaveValue("");
});

test("a member requests a server, an administrator answers it from the Requests tab (ADR 0267)", async ({ page }) => {
  await page.addInitScript(() => window.sessionStorage.setItem("tranibor.mock.role", "contributor"));
  await page.goto("/connectors/mcp-servers");
  await page.getByTestId("open-notion").click();
  await page.getByRole("dialog").getByRole("button", { name: "Request" }).click();
  await page.getByLabel("Why you need it (optional)").fill("for the wiki");
  await page.getByRole("button", { name: "Send the request" }).click();
  await expect(page.getByTestId("request-sent")).toBeVisible();
  await page.getByTestId("request-sent").getByRole("button", { name: "Close" }).click();
  await page.getByRole("tab", { name: /Requests \(\d+\)/ }).click();
  await expect(page.getByTestId("mcp-requests")).toContainText("Notion");
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);

  // An unlisted address.
  await page.getByRole("tab", { name: "Library" }).click();
  await page.getByRole("button", { name: "Request a server" }).click();
  await page.getByPlaceholder("https://mcp.example.com/mcp").fill("https://mcp.other.test/mcp");
  await page.getByRole("button", { name: "Send the request" }).click();
  await expect(page.getByTestId("request-sent")).toBeVisible();
});

test("an administrator refuses a request from the Requests tab", async ({ page }) => {
  await page.goto("/connectors/mcp-servers");
  await page.getByRole("tab", { name: /Requests \(\d+\)/ }).click();
  const row = page.getByTestId("mcp-request-mr-1");
  await expect(row).toContainText("mcp.pending.test");
  await row.getByRole("button", { name: "Refuse" }).click();
  await expect(row).toContainText("Refused");
});

test("approving a request from the inbox lands on its install form", async ({ page }) => {
  await page.goto("/inbox");
  await page.getByTestId("entry-mcp:mr-1").click();
  await page.getByRole("link", { name: "Approve" }).click();
  await expect(page).toHaveURL(/\/connectors\/mcp-servers\?request=mr-1$/);
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("tab", { name: /Requests \(\d+\)/ })).toHaveAttribute("aria-selected", "true");
});

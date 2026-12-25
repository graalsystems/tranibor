import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

/**
 * The journeys of the assistants' screens (S63-18) in a real browser, against a fake API
 * (`e2e-assistants/fake-api.mjs`): my assistants, a conversation (a streamed answer, the memory proposal and
 * the thumb, with nothing in the link to say whose it is), and the owner's installation form.
 * Run: `pnpm e2e:assistants` (CI). The Vitest files `assistants-*.test.tsx` prove each gesture on its own.
 */
const API = `http://127.0.0.1:${process.env.ASSISTANTS_API_PORT ?? "4200"}/api/v1`;

type Call = { method: string; path: string; body: unknown };
async function calls(request: import("@playwright/test").APIRequestContext): Promise<Call[]> {
  return (await (await request.get(`${API}/__calls`)).json()) as Call[];
}

test("from my assistants to a conversation: the streamed answer, the memory proposal, the thumb", async ({ page, request }) => {
  await page.goto("/assistants");
  await expect(page.getByText("One-on-one coach")).toBeVisible();
  await page.getByRole("button", { name: "Converse" }).click();

  // The link carries no hint: the conversation says it is the assistant `acme/coach`'s.
  await expect(page).toHaveURL(/\/ask\/c1$/);
  await expect(page.getByText("Start with")).toBeVisible();
  await expect(page.getByLabel("Citations")).toContainText("Coaching guide · v2");
  await expect(page.getByTestId("memory-proposals")).toContainText("Prefers short meetings");

  await page.getByLabel("Message", { exact: true }).fill("And then?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Ask what went well.")).toBeVisible();

  // Every answer has its thumb; the feedback goes to the conversation, naming the answer by its number. The
  // streamed answer has none until it is settled (S63-91): a click on the last thumb before that hit the first.
  await page.getByTestId("answer").filter({ hasText: "Ask what went well." }).getByRole("button", { name: "Bad answer" }).click();
  await page.getByLabel("Comment").fill("too vague");
  await page.getByRole("button", { name: "Send feedback" }).click();
  await expect(page.getByText("Thank you for your feedback.")).toBeVisible();
  const sent = (await calls(request)).filter((c) => c.path.endsWith("/feedback"));
  expect(sent.at(-1)).toMatchObject({ path: "/me/conversations/c1/feedback", body: { rating: "down", response: 2 } });
});

test("a write waiting for me shows what the source says it would change", async ({ page }) => {
  await page.goto("/ask/c1");
  await expect(page.getByText("Update Ada's phone")).toBeVisible();
  // in words, as label and value rows (S63-54), not as the raw JSON
  const diff = page.getByTestId("action-diff");
  await expect(diff).toContainText("Phone to");
  await expect(diff).toContainText("02");
  await expect(diff).not.toContainText('"to"');
});

test("cancelling a proposal offers quick reasons, and the reason reaches the API (ADR 0154 §7, S63-63)", async ({ page, request }) => {
  await page.goto("/ask/c1");
  // Each proposal is its own card with its own Confirm, and nothing confirms several at once.
  await expect(page.getByTestId("proposal-card")).toHaveCount(2);
  await expect(page.getByTestId("proposal-card").getByRole("button", { name: "Confirm" })).toHaveCount(2);
  // A card is a <section>: a <div> filter would climb to the list holding both waiting writes.
  const card = page.getByTestId("proposal-card").filter({ hasText: "Cancel order O-9" });
  await card.getByRole("button", { name: "Cancel" }).click();
  await expect(card.getByRole("button", { name: "Not now" })).toBeVisible();
  await card.getByRole("button", { name: "Wrong details" }).click();

  // The card leaves the waiting writes, and the reason went to the API, in the body, in English.
  await expect(page.getByText("Cancel order O-9")).toHaveCount(0);
  await expect(page.getByText("Update Ada's phone")).toBeVisible();
  const sent = (await calls(request)).filter((c) => c.method === "POST" && c.path === "/me/conversations/c1/actions/a2/refuse");
  expect(sent).toHaveLength(1);
  expect(sent[0]?.body).toEqual({ reason: "Wrong details" });
});

test("the memory page exports everything and adds a fact of my own", async ({ page, request }) => {
  await page.goto("/assistants/acme/coach");
  await expect(page.getByText("Prefers short meetings")).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export everything" }).click();
  expect((await download).suggestedFilename()).toBe("coach-memory.json");

  await page.getByLabel("Add a fact").fill("Reads Les Echos");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect
    .poll(async () => (await calls(request)).filter((c) => c.method === "PATCH" && c.path.endsWith("/memory/preferred_sources")).length)
    .toBeGreaterThan(0);
  const patch = (await calls(request)).filter((c) => c.method === "PATCH").at(-1);
  expect(patch?.body).toEqual({ action: "add", content: "Reads Les Echos" });
});

test("a conversation opened from the list shows the same memory proposals", async ({ page }) => {
  await page.goto("/conversations");
  await expect(page).toHaveURL(/\/ask$/);
  await page.getByRole("link", { name: "Preparing Ada" }).click();
  await expect(page.getByTestId("memory-proposals")).toContainText("Prefers short meetings");
});

test("an owner installs an assistant with the form its config_schema draws", async ({ page, request }) => {
  await page.goto("/assistants/manage/new");
  // Installing has its own page since OR-1204-21 (ADR 0265); the list only links to it.
  // The session's current organisation is `northwind`; the owner installs in `acme`.
  await page.getByLabel("Current organisation").selectOption({ label: "Acme" });
  await page.getByLabel("Plugin").selectOption("coaching");
  await page.getByLabel("Assistant").selectOption("one-on-one-coach");
  // The defaults are in, the required field without one is asked for, the list of URLs is typed as a URL list.
  await expect(page.getByLabel(/company name/i)).toHaveValue("Globex");
  await page.getByLabel(/hr contact/i).fill("hr@acme.test");
  await page.getByLabel(/embed origins/i).fill("https://scorecard.example.org, https://hr.example.org");
  // A oneOf of constants is a choice, a nullable integer a number field, a list of `$ref`'d objects an item list.
  await page.getByLabel("tone").selectOption({ label: "Direct" });
  await page.getByLabel("review days").fill("14");
  await page.getByRole("button", { name: "Add an item" }).click();
  await page.getByLabel("label").fill("Feedback");
  await page.getByRole("button", { name: /^Install/ }).click();
  // The click returns before the request leaves: wait for the fake API to have recorded it (#3127).
  const installs = async () => (await calls(request)).filter((c) => c.method === "POST" && c.path === "/orgs/acme/assistants");
  await expect.poll(async () => (await installs()).length).toBeGreaterThan(0);
  expect((await installs()).at(-1)?.body).toMatchObject({
    plugin: "coaching",
    assistant: "one-on-one-coach",
    config: {
      company_name: "Globex",
      hr_contact: "hr@acme.test",
      embed_origins: ["https://scorecard.example.org", "https://hr.example.org"],
      tone: "direct",
      review_days: 14,
      topics: [{ label: "Feedback" }],
    },
  });
});

test("an owner reveals a task's event door, reads the events journal and seals a Teams webhook", async ({ page, request }) => {
  await page.goto("/assistants/manage/coach");
  await page.getByLabel("Current organisation").selectOption({ label: "Acme" });
  await expect(page.getByText("The key below is a secret")).toBeVisible();
  await page.getByLabel("Task", { exact: true }).fill("new_ticket");
  await page.getByRole("button", { name: "Show the URL and key" }).click();
  await expect(page.getByTestId("event-key")).toContainText("chev_e2e_secret");
  await expect(page.getByTestId("event-key")).toContainText("/tasks/new_ticket/events");
  await expect(page.getByText("run started for ada")).toBeVisible();

  await expect(page.getByText("Not configured")).toBeVisible();
  await page.getByLabel("Teams webhook URL").fill("https://example.webhook.office.com/secret-path");
  await page.getByRole("button", { name: "Seal the URL" }).click();
  await expect(page.getByText(/version 1/)).toBeVisible();
  await expect(page.locator("body")).not.toContainText("secret-path");
  const put = (await calls(request)).filter((c) => c.method === "PUT" && c.path.endsWith("/delivery/teams"));
  expect(put.at(-1)?.body).toEqual({ webhook_url: "https://example.webhook.office.com/secret-path" });
  await page.getByRole("button", { name: "Remove" }).click();
  await page.getByRole("button", { name: "Remove" }).last().click();
  await expect(page.getByText("Not configured")).toBeVisible();
});

/** The exact effort, one step from the modes (ADR 0361 §2): its own list, under the list of models. */
async function openEffort(page: import("@playwright/test").Page, entry = "Choose a precise model…", title = "Reasoning effort") {
  await page.getByTestId("mode-chip").click();
  await page.getByRole("menuitem", { name: entry }).click();
  return page.getByRole("menu", { name: title });
}

test("Enter on an effort level chooses it and never sends the message being written (S63-91)", async ({ page, request }) => {
  await page.goto("/ask/c1");
  await page.waitForLoadState("networkidle"); // hydrated: a key before that is lost
  const box = page.getByLabel("Message", { exact: true });
  await box.fill("half-written draft");
  await openEffort(page);
  // The list takes the focus in the frame after it opens. A focus set before that is lost: Enter then took the
  // level already in force, the list closed and nothing was saved (#3854).
  await expect(page.getByRole("menuitemradio", { name: "Default (Claude Sonnet)" })).toBeFocused();
  // The levels are opened from the composer's <form>: in Chromium, Enter on a control of a form can submit it
  // (implicit submission), which jsdom does not do. Only a real browser proves the draft stays.
  await page.getByRole("menuitemradio", { name: "High" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menuitemradio", { name: "High" }), "the levels close once one is chosen").toHaveCount(0);
  await expect
    .poll(async () => (await calls(request)).filter((c) => c.method === "PATCH" && c.path === "/me/conversations/c1").map((c) => c.body))
    .toContainEqual({ effort: "high" });
  await expect(box).toHaveValue("half-written draft");
  const sent = (await calls(request)).filter((c) => c.path === "/me/conversations/c1/messages" && (c.body as { input?: string } | null)?.input === "half-written draft");
  expect(sent, "the draft was sent").toHaveLength(0);
});

test("the arrows move between effort levels without saving any; Enter saves the one reached (S63-91)", async ({ page, request }) => {
  await page.goto("/ask/c1");
  await page.waitForLoadState("networkidle"); // hydrated: a key before that is lost
  const patches = async () =>
    (await calls(request)).filter((c) => c.method === "PATCH" && c.path === "/me/conversations/c1").map((c) => c.body);
  const before = (await patches()).length;
  const levels = await openEffort(page);
  await expect(page.getByRole("menuitemradio", { name: "Default (Claude Sonnet)" })).toBeFocused();
  // In Chromium an arrow key on a native radio checks the next one and fires its change: the levels used to
  // save and close on every arrow press. Only a real browser proves the arrows now only move the focus.
  await page.keyboard.press("Tab");
  await expect(levels.getByRole("menuitemradio", { name: "Default", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitemradio", { name: "Low" })).toBeFocused();
  await expect(levels.getByRole("menuitemradio"), "the arrows leave the levels open").toHaveCount(6);
  expect((await patches()).length, "an arrow saved a level").toBe(before);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menuitemradio"), "the levels close once one is chosen").toHaveCount(0);
  await expect.poll(async () => (await patches()).slice(before)).toEqual([{ effort: "low" }]);
});

/** Where the open effort levels sit, against the screen and the page's own width. */
function effortLevelsBox(page: Page) {
  return page.getByRole("dialog", { name: "Mode" }).evaluate((el) => {
    const box = el.getBoundingClientRect();
    return {
      left: box.left,
      right: box.right,
      innerWidth: window.innerWidth,
      scrollWidth: document.documentElement.scrollWidth,
      cut: [...el.querySelectorAll<HTMLElement>("[id$='-hint']")].filter((hint) => hint.scrollWidth > hint.clientWidth + 1).length,
    };
  });
}

test.describe("for a French reader on a phone", () => {
  test.use({ locale: "fr-FR" });
  for (const width of [390, 360]) {
    test(`the effort levels open whole inside a ${width} px screen, with no sideways scroll (S63-91b)`, async ({ page }) => {
      await page.setViewportSize({ width, height: 844 });
      await page.goto("/ask/c1");
      await page.waitForLoadState("networkidle");
      // A menu opened at its chip's start once ran past the screen's right edge (S63-91b).
      const levels = await openEffort(page, "Choisir un modèle précis…", "Effort de raisonnement"); // lang: fr-ok
      await expect(levels.getByRole("menuitemradio")).toHaveCount(6);
      const box = await effortLevelsBox(page);
      expect(box.right, "the menu's right edge is on the screen").toBeLessThanOrEqual(box.innerWidth);
      expect(box.left, "the menu's left edge is on the screen").toBeGreaterThanOrEqual(0);
      expect(box.scrollWidth, "the page scrolls sideways").toBe(box.innerWidth);
      expect(box.cut, "a hint is cut").toBe(0);
      await page.screenshot({ path: test.info().outputPath(`effort-${width}.png`), fullPage: false });
    });
  }
});

// Both themes (ADR 0043), as the console's gate.
for (const theme of ["light", "dark"] as const) {
  test(`a discussion, its waiting bar and its effort levels open, has no accessibility violation in ${theme} (S63-91b)`, async ({ page }) => {
    const items = [
      { kind: "human_step", id: "r1", what: "Approve the release of version 1.2", where: { work_item_id: "w-r1", work_item_key: "REC-12" }, since: "2026-11-10T08:00:00Z", decision: { method: "POST", path: "/work-items/w-r1/decisions", url: "/tickets/REC-12" } },
    ];
    await page.route("**/api/v1/me/pending**", (route) => route.fulfill({ json: { items } }));
    await page.addInitScript((choice) => window.localStorage.setItem("tranibor.theme", choice), theme);
    await page.goto("/ask/c1");
    await expect(page.locator("html")).toHaveAttribute("data-mode", theme);
    await page.waitForLoadState("networkidle");
    await expect(page.getByTestId("answer").first()).toBeVisible();
    await page.getByRole("button", { name: "1 waiting for your decision" }).click();
    await expect(page.getByTestId("waiting-what")).toHaveCount(1);
    const levels = await openEffort(page);
    await expect(levels.getByRole("menuitemradio")).toHaveCount(6);
    // As the console's own gate (e2e/accessibility.spec.ts): any violation fails, best practices included. The
    // messages' headings used to be h3 under the discussion's h1 (heading-order).
    const result = await new AxeBuilder({ page })
      .include("[data-ask-discussion]")
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"])
      .analyze();
    expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
  });
}

test("on a phone, each waiting request is a sentence that can be read whole (S63-91)", async ({ page }) => {
  const BUDGET =
    "the gateway refused the run's key: {'code': -32603, 'message': 'Internal error: Budget has been exceeded! Key=run-1 Current cost: 0.74'}";
  const step = (id: string, key: string, what: string) => ({
    kind: "human_step",
    id,
    what,
    where: { work_item_id: `w-${id}`, work_item_key: key },
    since: "2026-11-10T08:00:00Z",
    decision: { method: "POST", path: `/work-items/w-${id}/decisions`, url: `/tickets/${key}` },
  });
  const items = [
    step("r1", "REC-14", BUDGET),
    step("r2", "REC-12", "Approve the release of version 1.2 to production for the three customers who asked for it"),
    step("r3", "REC-9", "A step of the workflow waits for you"),
  ];
  await page.route("**/api/v1/me/pending**", (route) => route.fulfill({ json: { items } }));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/ask/c1");
  await page.getByRole("button", { name: "3 waiting for your decision" }).click();
  await page.getByRole("button", { name: "Details" }).click();
  const lines = page.getByTestId("waiting-what");
  await expect(lines).toHaveCount(3);
  await expect(lines.first()).toHaveText("The budget of this ticket is spent.");
  for (const line of await lines.all()) {
    await expect(line).toBeVisible();
    const shape = await line.evaluate((el) => ({
      width: el.getBoundingClientRect().width,
      cut: el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1,
    }));
    // Before S63-91's fix the sentence shrank to nothing on a phone (the key and the buttons kept the line).
    expect(shape.width, "the sentence keeps most of the line").toBeGreaterThan(200);
    expect(shape.cut, "the sentence is cut").toBe(false);
  }
  await page.screenshot({ path: test.info().outputPath("waiting-390.png"), fullPage: false });
});

test("a file pasted after a click on an answer's text goes to the box (S63-91)", async ({ page, request }) => {
  await page.goto("/ask/c1");
  await page.waitForLoadState("networkidle"); // hydrated: the listener is in place
  // A click on the text of an answer moves the focus out of the thread (to the page's <main>, or the body), and
  // Chromium sends a paste to the focused element: a listener on the thread alone never heard it.
  await page.getByTestId("answer").first().getByText("Start with").click();
  const focused = await page.evaluate(() => {
    const active = document.activeElement;
    return { tag: active?.tagName ?? null, inThread: !!active?.closest('[data-testid="ask-thread"]') };
  });
  expect(focused.inThread, `the focus is on ${focused.tag}, outside the thread`).toBe(false);
  const prevented = await page.evaluate(() => {
    const data = new DataTransfer();
    data.items.add(new File(["# shot"], "pasted-shot.md", { type: "text/markdown" }));
    const event = new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true });
    (document.activeElement ?? document.body).dispatchEvent(event);
    return event.defaultPrevented;
  });
  expect(prevented, "the discussion took the paste").toBe(true);
  const chips = page.getByTestId("composer-files").getByRole("listitem");
  await expect(chips).toHaveCount(1);
  await expect(chips.first()).toContainText("pasted-shot.md");
  await expect
    .poll(async () => (await calls(request)).filter((c) => c.method === "POST" && c.path === "/me/conversations/c1/files").map((c) => c.body))
    .toContainEqual({ multipart: true, filenames: ["pasted-shot.md"] });
});

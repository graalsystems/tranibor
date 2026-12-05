import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

/**
 * The Ask home and its list (S63-90) in a real browser, against the fake API (`e2e-assistants/fake-api.mjs`):
 * asking from the start screen opens a NEW discussion and streams its answer there, a file given before sending
 * goes to that discussion, Ctrl+Shift+O comes back to the start screen, and the list's actions sit in a menu.
 * Run: `pnpm e2e:assistants` (CI). `tests/ask-start.test.tsx` and `tests/ask-discussions.test.tsx` prove each
 * gesture on its own.
 */
const API = `http://127.0.0.1:${process.env.ASSISTANTS_API_PORT ?? "4200"}/api/v1`;

type Call = { method: string; path: string; body: unknown };
async function calls(request: import("@playwright/test").APIRequestContext): Promise<Call[]> {
  return (await (await request.get(`${API}/__calls`)).json()) as Call[];
}

test("asking on the start screen opens a new discussion and streams the answer there", async ({ page, request }) => {
  const urls: string[] = [];
  page.on("request", (r) => urls.push(r.url()));
  await page.goto("/ask");
  await page.waitForLoadState("networkidle");
  const question = "What changed on billing this week? (home question)";
  const box = page.getByTestId("start-composer").getByLabel("Message");
  await expect(box).toBeFocused();
  await box.fill(question);
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(/\/ask\/n\d+$/);
  const id = new URL(page.url()).pathname.split("/").pop()!;
  await expect(page.getByText(question).first()).toBeVisible();
  await expect(page.getByText("Here is where things stand.").first()).toBeVisible();

  const all = await calls(request);
  const opening = all.filter((c) => c.method === "POST" && c.path === "/me/conversations" && (c.body as { reuse?: string } | null)?.reuse === undefined);
  expect(opening.at(-1)!.body).toEqual({ org: "northwind", about: { kind: "organisation" } });
  const sent = all.filter((c) => c.path === `/me/conversations/${id}/messages`);
  expect(sent).toHaveLength(1);
  expect(sent[0]!.body).toMatchObject({ input: question });
  // The question never travelled in a URL.
  expect(urls.filter((u) => u.includes("home%20question") || u.includes("home+question"))).toEqual([]);
});

test("a file given before sending goes to the new discussion, and the message is about it", async ({ page, request }) => {
  await page.goto("/ask");
  await page.waitForLoadState("networkidle");
  await page.getByTestId("start-file-input").setInputFiles({ name: "notes.md", mimeType: "text/markdown", buffer: Buffer.from("# Notes") });
  await expect(page.getByTestId("start-files")).toContainText("notes.md");
  await page.getByTestId("start-composer").getByLabel("Message").fill("Summarise my notes");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page).toHaveURL(/\/ask\/n\d+$/);
  const id = new URL(page.url()).pathname.split("/").pop()!;
  await expect(page.getByText("Here is where things stand.").first()).toBeVisible();
  const all = await calls(request);
  expect(all.filter((c) => c.method === "POST" && c.path === `/me/conversations/${id}/files`)).toHaveLength(1);
  expect(all.find((c) => c.path === `/me/conversations/${id}/messages`)!.body).toMatchObject({ input: "Summarise my notes", files: [`${id}-f1`] });
});

test("Ctrl+Shift+O and New discussion come back to the start screen; a row's actions are in its menu", async ({ page }) => {
  await page.goto("/ask/c1");
  await expect(page.getByText("Start with")).toBeVisible();
  await expect(async () => {
    await page.keyboard.press("Control+Shift+O");
    await expect(page).toHaveURL(/\/ask$/, { timeout: 1000 });
  }).toPass({ timeout: 15_000 });
  await expect(page.getByTestId("start-composer").getByLabel("Message")).toBeFocused();

  const list = page.getByRole("navigation", { name: "Your discussions" });
  await list.getByRole("link", { name: "Preparing Ada" }).click();
  await expect(page).toHaveURL(/\/ask\/c1$/);
  await list.getByRole("link", { name: /New discussion/ }).click();
  await expect(page).toHaveURL(/\/ask$/);

  const row = list.getByTestId("discussion-row").filter({ hasText: "Summary of the security review" });
  await expect(row).toContainText("Expires in 3 d");
  await row.hover();
  await row.getByRole("button", { name: "More actions for Summary of the security review" }).click();
  await expect(page.getByRole("menuitem")).toHaveText(["Pin", "Rename", "Delete"]);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
});

test.describe("on a touch screen", () => {
  // A phone: a coarse pointer, no hover. The rows' "⋯" is always there, and the age and the expiry stay beside it.
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("a row in the drawer keeps its age and its expiry warning next to its menu", async ({ page }) => {
    await page.goto("/ask");
    expect(await page.evaluate(() => window.matchMedia("(pointer: coarse)").matches)).toBe(true);
    await page.getByRole("button", { name: "Your discussions" }).tap();
    const drawer = page.getByRole("dialog", { name: "Your discussions" });
    const row = drawer.getByTestId("discussion-row").filter({ hasText: "Summary of the security review" });
    await expect(row.getByText("Expires in 3 d")).toBeVisible();
    await expect(drawer.getByTestId("discussion-row").filter({ hasText: "Preparing Ada" }).getByTestId("discussion-age")).toBeVisible();
    // Its menu taken in hand and put back: the focus stays in the row, and the warning with it.
    const more = row.getByRole("button", { name: "More actions for Summary of the security review" });
    await expect(more).toBeVisible();
    await more.tap();
    await expect(page.getByRole("menuitem")).toHaveText(["Pin", "Rename", "Delete"]);
    await page.keyboard.press("Escape");
    await expect(more).toBeFocused();
    await expect(row.getByText("Expires in 3 d")).toBeVisible();
  });
});

/**
 * The effort chip's selected words fit its box: the select is at least as wide as Chromium makes the same select
 * when it sizes it to the chosen option (`field-sizing: content`). A fixed `w-28` cut the French default label short.
 */
async function effortFits(page: import("@playwright/test").Page): Promise<{ width: number; needed: number; text: string }> {
  return page.getByTestId("start-effort").getByRole("combobox").evaluate((element) => {
    const select = element as HTMLSelectElement;
    const probe = select.cloneNode(true) as HTMLSelectElement;
    probe.value = select.value;
    probe.style.width = "auto";
    probe.style.setProperty("field-sizing", "content");
    probe.style.position = "absolute";
    probe.style.visibility = "hidden";
    select.parentElement!.appendChild(probe);
    const needed = probe.getBoundingClientRect().width;
    probe.remove();
    return { width: select.getBoundingClientRect().width, needed, text: select.selectedOptions[0]?.textContent ?? "" };
  });
}

/** The filter toggles sit on one line and need no sideways scroll. */
async function filtersOnOneLine(scope: import("@playwright/test").Locator): Promise<{ tops: number[]; overflow: number }> {
  return scope.getByTestId("discussion-filters").evaluate((group) => ({
    tops: [...group.querySelectorAll("button")].map((b) => Math.round(b.getBoundingClientRect().top)),
    overflow: group.scrollWidth - group.clientWidth,
  }));
}

test.describe("for a French reader", () => {
  test.use({ locale: "fr-FR", viewport: { width: 1440, height: 900 } });

  test("the effort chip shows \"Par défaut\" whole and the filters stay on one line", async ({ page }) => { // lang: fr-ok
    await page.goto("/ask");
    const select = page.getByTestId("start-effort").getByRole("combobox");
    await expect(select).toHaveAccessibleName("Effort de raisonnement"); // lang: fr-ok
    const fit = await effortFits(page);
    expect(fit.text).toBe("Par défaut"); // lang: fr-ok
    expect(fit.width).toBeGreaterThanOrEqual(fit.needed - 0.5);
    const list = page.getByRole("navigation", { name: "Vos discussions" }); // lang: fr-ok
    await expect(list.getByRole("button", { name: "Épinglées" })).toBeVisible(); // lang: fr-ok
    const filters = await filtersOnOneLine(list);
    expect(new Set(filters.tops).size).toBe(1);
    expect(filters.overflow).toBeLessThanOrEqual(0);
  });

  test("the open discussion keeps its \"Expire dans 3 j\", even under the pointer", async ({ page }) => { // lang: fr-ok
    await page.goto("/ask/c4");
    const list = page.getByRole("navigation", { name: "Vos discussions" }); // lang: fr-ok
    const row = list.getByTestId("discussion-row").filter({ hasText: "Summary of the security review" });
    await expect(row).toHaveAttribute("data-active", "true");
    await expect(row.getByText("Expire dans 3 j")).toBeVisible(); // lang: fr-ok
    await row.hover();
    await expect(row.getByText("Expire dans 3 j")).toBeVisible(); // lang: fr-ok
    await expect(row.getByRole("button", { name: "Plus d'actions pour Summary of the security review" })).toBeVisible(); // lang: fr-ok
  });
});

test.describe("for a French reader on a phone", () => {
  test.use({ locale: "fr-FR", viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("the effort chip shows \"Par défaut\" whole and the drawer's filters stay on one line", async ({ page }) => { // lang: fr-ok
    await page.goto("/ask");
    await expect(page.getByTestId("start-effort").getByRole("combobox")).toHaveAccessibleName("Effort de raisonnement"); // lang: fr-ok
    const fit = await effortFits(page);
    expect(fit.text).toBe("Par défaut"); // lang: fr-ok
    expect(fit.width).toBeGreaterThanOrEqual(fit.needed - 0.5);
    await page.getByRole("button", { name: "Vos discussions" }).tap(); // lang: fr-ok
    const drawer = page.getByRole("dialog", { name: "Vos discussions" }); // lang: fr-ok
    await expect(drawer.getByRole("button", { name: "Épinglées" })).toBeVisible(); // lang: fr-ok
    const filters = await filtersOnOneLine(drawer);
    expect(new Set(filters.tops).size).toBe(1);
    expect(filters.overflow).toBeLessThanOrEqual(0);
  });
});

test("in English too, the effort chip's words fit and the filters stay on one line", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/ask");
  await expect(page.getByTestId("start-effort").getByRole("combobox")).toHaveAccessibleName("Reasoning effort");
  const fit = await effortFits(page);
  expect(fit.text).toBe("Default");
  expect(fit.width).toBeGreaterThanOrEqual(fit.needed - 0.5);
  const filters = await filtersOnOneLine(page.getByRole("navigation", { name: "Your discussions" }));
  expect(new Set(filters.tops).size).toBe(1);
  expect(filters.overflow).toBeLessThanOrEqual(0);
});

test("the start screen and its list have no accessibility violation",async ({ page }) => {
  await page.goto("/ask");
  await page.waitForLoadState("networkidle");
  await expect(page.getByRole("navigation", { name: "Your discussions" }).getByTestId("discussion-row").first()).toBeVisible();
  const result = await new AxeBuilder({ page }).include("#content").analyze();
  expect(result.violations).toEqual([]);
});

/**
 * Each item of the open menu is what a pointer at its right edge (6 px in) and its middle finds: no later row's
 * "⋯" painted over it, no list scroller cutting it off, nothing outside the screen. A menu drawn inside its row's
 * wrapper failed both: the rows below covered its right side, and the last rows' menus were cut at the list's end.
 */
async function itemsHit(page: import("@playwright/test").Page): Promise<{ label: string; hit: string }[]> {
  const menu = page.getByRole("menu");
  await expect(menu.getByRole("menuitem")).toHaveCount(3);
  return menu.getByRole("menuitem").evaluateAll((items) =>
    items.map((item) => {
      const box = item.getBoundingClientRect();
      const found = document.elementFromPoint(box.right - 6, box.top + box.height / 2);
      const hit = found && item.contains(found) ? "itself" : (found?.closest("[aria-label]")?.getAttribute("aria-label") ?? found?.tagName ?? "nothing");
      return { label: item.textContent ?? "", hit };
    }),
  );
}
// Pin or Unpin, Rename, Delete: each one found where it is drawn.
const allHit = [
  { label: expect.stringMatching(/^(Pin|Unpin)$/), hit: "itself" },
  { label: "Rename", hit: "itself" },
  { label: "Delete", hit: "itself" },
];

async function openRowMenu(row: import("@playwright/test").Locator, touch: boolean): Promise<void> {
  const more = row.getByRole("button", { name: /^More actions for / });
  if (touch) await more.tap();
  else {
    await row.hover();
    await more.click();
  }
}

/**
 * Scrolls the list to its end and says how much room is left under its last row, inside the list's scroller: a
 * menu that opened downwards there, inside the scroller, was cut off. The list must overflow for that to be so.
 */
async function lastRowAtTheEnd(rows: import("@playwright/test").Locator): Promise<{ overflows: boolean; room: number }> {
  return rows.last().evaluate((row) => {
    let scroller = row.parentElement;
    while (scroller && getComputedStyle(scroller).overflowY !== "auto") scroller = scroller.parentElement;
    if (!scroller) return { overflows: false, room: Infinity };
    scroller.scrollTop = scroller.scrollHeight;
    return { overflows: scroller.scrollHeight > scroller.clientHeight, room: scroller.getBoundingClientRect().bottom - row.getBoundingClientRect().bottom };
  });
}

test.describe("the rows' menus on a desktop", () => {
  test("the first row's menu is above the rows below it, to its right edge", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/ask");
    const rows = page.getByRole("navigation", { name: "Your discussions" }).getByTestId("discussion-row");
    await expect(rows.nth(3)).toBeVisible();
    await openRowMenu(rows.first(), false);
    expect(await itemsHit(page)).toEqual(allHit);
  });

  test("the last row's menu is whole on a short screen: it opens upwards", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 480 });
    await page.goto("/ask");
    const rows = page.getByRole("navigation", { name: "Your discussions" }).getByTestId("discussion-row");
    await expect(rows.nth(3)).toBeAttached();
    const end = await lastRowAtTheEnd(rows);
    expect(end.overflows).toBe(true);
    expect(end.room).toBeLessThan(60);
    await openRowMenu(rows.last(), false);
    expect(await itemsHit(page)).toEqual(allHit);
  });
});

test.describe("the rows' menus in the phone drawer", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("the first row's menu covers the rows' \"⋯\" below it", async ({ page }) => {
    await page.goto("/ask");
    await page.getByRole("button", { name: "Your discussions" }).tap();
    const drawer = page.getByRole("dialog", { name: "Your discussions" });
    const rows = drawer.getByTestId("discussion-row");
    await expect(rows.nth(3)).toBeVisible();
    await openRowMenu(rows.first(), true);
    expect(await itemsHit(page)).toEqual(allHit);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("menu")).toHaveCount(0);
  });

  test("the last row's menu is whole on a small phone: it opens upwards, and its Delete answers a tap", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 560 });
    await page.goto("/ask");
    await page.getByRole("button", { name: "Your discussions" }).tap();
    const rows = page.getByRole("dialog", { name: "Your discussions" }).getByTestId("discussion-row");
    await expect(rows.nth(3)).toBeAttached();
    const end = await lastRowAtTheEnd(rows);
    expect(end.overflows).toBe(true);
    expect(end.room).toBeLessThan(60);
    // The row stays under the finger: a menu drawn inside the list made it scroll the row away to show itself.
    const before = (await rows.last().boundingBox())!.y;
    await openRowMenu(rows.last(), true);
    await expect(page.getByRole("menu")).toBeVisible();
    expect(Math.abs((await rows.last().boundingBox())!.y - before)).toBeLessThan(1);
    expect(await itemsHit(page)).toEqual(allHit);
    // A tap on the right of Delete asks for the deletion of that row, not another row's menu.
    const deleteItem = page.getByRole("menuitem", { name: "Delete" });
    const box = (await deleteItem.boundingBox())!;
    await page.touchscreen.tap(box.x + box.width - 6, box.y + box.height / 2);
    await expect(page.getByRole("dialog", { name: "Delete this discussion?" })).toBeVisible();
  });

  test("cancelling the delete confirmation, by its button or Escape, leaves the drawer open", async ({ page }) => {
    await page.goto("/ask");
    await page.getByRole("button", { name: "Your discussions" }).tap();
    const drawer = page.getByRole("dialog", { name: "Your discussions" });
    const row = drawer.getByTestId("discussion-row").filter({ hasText: "Draft the release notes for 0.31" });
    const confirmation = page.getByRole("dialog", { name: "Delete this discussion?" });

    await openRowMenu(row, true);
    await page.getByRole("menuitem", { name: "Delete" }).tap();
    await confirmation.getByRole("button", { name: "Cancel" }).tap();
    await expect(confirmation).toBeHidden();
    await expect(drawer).toBeVisible();
    await expect(row).toBeVisible();

    await openRowMenu(row, true);
    await page.getByRole("menuitem", { name: "Delete" }).tap();
    await expect(confirmation).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(confirmation).toBeHidden();
    await expect(drawer).toBeVisible();

    // The drawer's own Escape still closes it.
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
  });
});

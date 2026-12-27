import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * The mode's chip and its list of models (S63-92, S63-172, ADR 0327, ADR 0361) in a real browser, with the three
 * models the fake API allows: on a phone the chip never pushes the Send button out of the box nor lets the page
 * scroll sideways, it keeps its words on one line, and the open menu of models lies inside the window, under the top bar, at every width (the
 * home's box sits in the middle of the page: a menu that opened upwards from it ran under the top bar). The thread
 * is served its own short `c1`, whatever the other specs added to the fake API's.
 * Run: `pnpm e2e:assistants` (CI).
 */
const SHORT = {
  id: "c1",
  title: "Preparing Ada",
  agent: "coach",
  agent_version: 1,
  installation_id: "i1",
  status: "open",
  turns: 1,
  cost_usd: 0.01,
  model: null,
  resolved_model: "platform/claude-sonnet",
  created_at: "2026-11-10T10:00:00Z",
  last_activity_at: "2026-11-10T10:00:00Z",
  messages: [
    { role: "user", content: "How do I open the meeting?" },
    { role: "assistant", content: "Start with **a question**.", response: 1 },
  ],
};

async function shortDiscussion(page: Page) {
  await page.route(
    (url) => url.pathname === "/api/v1/me/conversations/c1",
    (route) => (route.request().method() === "GET" ? route.fulfill({ json: SHORT }) : route.fallback()),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/me/conversations/c1/actions",
    (route) => route.fulfill({ json: { items: [] } }),
  );
}

const WORDS = {
  en: { send: "Send", chip: "Mode: Balanced", default: "Default (Claude Sonnet)", mode: "Balanced", precise: "Choose a precise model…" },
  fr: { send: "Envoyer", chip: "Mode : Équilibré", default: "Par défaut (Claude Sonnet)", mode: "Équilibré", precise: "Choisir un modèle précis…" }, // lang: fr-ok
} as const;

const PAGES = [
  { name: "thread", path: "/ask/c1", form: 'main [data-testid="ask-thread"] [data-testid="composer"]' },
  { name: "home", path: "/ask", form: '[data-testid="start-composer"]' },
] as const;

/** Where the Send button and the model chip lie against their box and the window, and whether the page scrolls sideways. */
async function measure(page: Page, form: Locator, send: Locator, chip: Locator) {
  const edges = async (where: Locator) => {
    const box = (await where.boundingBox())!;
    return { left: Math.round(box.x), right: Math.round(box.x + box.width) };
  };
  return {
    form: await edges(form),
    send: await edges(send),
    chip: await edges(chip),
    // The Send button is what a tap at its middle finds: nothing (the chip) painted over it.
    sendHit: await send.evaluate((button) => {
      const r = button.getBoundingClientRect();
      const found = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return !!found && button.contains(found);
    }),
    ...(await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }))),
  };
}

for (const size of [
  { width: 390, height: 844 },
  { width: 360, height: 740 },
]) {
  for (const lang of ["en", "fr"] as const) {
    test.describe(`on a ${size.width} px phone, in ${lang}`, () => {
      test.use({ locale: lang === "fr" ? "fr-FR" : "en-US", viewport: size, hasTouch: true, isMobile: true });

      for (const where of PAGES) {
        test(`the ${where.name}'s box keeps its Send button whole beside the mode, with no sideways scroll`, async ({ page }) => {
          const words = WORDS[lang];
          await shortDiscussion(page);
          await page.goto(where.path);
          const form = page.locator(where.form);
          const chip = form.getByTestId("mode-chip");
          await expect(chip).toBeVisible();
          await expect(chip).toHaveAccessibleName(words.chip);
          const send = form.getByRole("button", { name: words.send, exact: true });
          await expect(send).toBeVisible();
          const at = await measure(page, form, send, chip);
          expect(at.send.left, "the Send button starts inside the box").toBeGreaterThanOrEqual(at.form.left);
          expect(at.send.right, "the Send button ends inside the box").toBeLessThanOrEqual(at.form.right);
          expect(at.chip.right, "the chip ends before the Send button").toBeLessThanOrEqual(at.send.left);
          expect(at.sendHit, "nothing covers the Send button").toBe(true);
          expect(at.scrollWidth, "no sideways scroll").toBe(at.innerWidth);
          // The chip keeps its word whole and on one line.
          const label = chip.getByText(words.mode, { exact: true });
          const fit = await label.evaluate((el) => ({
            lines: Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight)),
            cut: el.scrollWidth - el.clientWidth,
          }));
          expect(fit, `"${words.mode}" whole, on one line`).toEqual({ lines: 1, cut: 0 });
        });
      }
    });
  }
}

/** The open menu of models: its box against the window and the top bar, and what a tap on its default item finds. */
async function menuAt(page: Page, name: string, first: string) {
  const menu = page.getByRole("dialog", { name });
  await expect(menu.getByRole("menuitemradio", { name: first })).toBeVisible();
  return menu.evaluate((dialog, first) => {
    const box = dialog.getBoundingClientRect();
    const bar = document.querySelector("[data-top-bar]")!.getBoundingClientRect();
    const item = [...dialog.querySelectorAll('[role="menuitemradio"]')].find((el) => el.textContent?.startsWith(first))!;
    const r = item.getBoundingClientRect();
    const found = document.elementFromPoint(r.left + 12, r.top + r.height / 2);
    return {
      left: box.left,
      right: box.right,
      top: box.top,
      bottom: box.bottom,
      barBottom: bar.bottom,
      width: window.innerWidth,
      height: window.innerHeight,
      defaultHit: !!found && item.contains(found),
      scrollWidth: document.documentElement.scrollWidth,
    };
  }, first);
}

for (const size of [
  { width: 1440, height: 900, phone: false },
  { width: 390, height: 844, phone: true },
]) {
  for (const lang of ["en", "fr"] as const) {
    test.describe(`the menu of models at ${size.width}x${size.height}, in ${lang}`, () => {
      test.use({
        locale: lang === "fr" ? "fr-FR" : "en-US",
        viewport: { width: size.width, height: size.height },
        ...(size.phone ? { hasTouch: true, isMobile: true } : {}),
      });

      for (const where of PAGES) {
        test(`on the ${where.name}, it lies inside the window and under the top bar, its default choice in sight`, async ({ page }) => {
          const words = WORDS[lang];
          await shortDiscussion(page);
          await page.goto(where.path);
          const chip = page.locator(where.form).getByTestId("mode-chip");
          await expect(chip).toBeVisible();
          const precise = page.getByRole("menuitem", { name: words.precise });
          // The page is server-rendered: a press before it hydrates is lost, so press until the menu opens.
          await expect(async () => {
            if (size.phone) await chip.tap();
            else await chip.click();
            await expect(precise).toBeVisible({ timeout: 1000 });
          }).toPass({ timeout: 15_000 });
          if (size.phone) await precise.tap();
          else await precise.click();
          const menu = await menuAt(page, "Mode", words.default);
          expect(menu.left, "starts inside the window").toBeGreaterThanOrEqual(0);
          expect(menu.right, "ends inside the window").toBeLessThanOrEqual(menu.width);
          expect(menu.top, "starts under the top bar").toBeGreaterThanOrEqual(menu.barBottom);
          expect(menu.bottom, "ends inside the window").toBeLessThanOrEqual(menu.height);
          expect(menu.defaultHit, "the default choice is what a tap on it finds").toBe(true);
          expect(menu.scrollWidth, "no sideways scroll").toBe(menu.width);
        });
      }
    });
  }
}

test("the thread with its menu of models open has no accessibility violation", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await shortDiscussion(page);
  await page.goto("/ask/c1");
  await page.locator(PAGES[0].form).getByTestId("mode-chip").click();
  await page.getByRole("menuitem", { name: WORDS.en.precise }).click();
  await expect(page.getByRole("dialog", { name: "Mode" }).getByRole("menuitemradio", { name: WORDS.en.default })).toBeVisible();
  const result = await new AxeBuilder({ page }).include("#content").analyze();
  expect(result.violations).toEqual([]);
});

test("the home with its menu of models open has no accessibility violation", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/ask");
  await page.locator(PAGES[1].form).getByTestId("mode-chip").click();
  await page.getByRole("menuitem", { name: WORDS.en.precise }).click();
  await expect(page.getByRole("dialog", { name: "Mode" }).getByRole("menuitemradio", { name: WORDS.en.default })).toBeVisible();
  const result = await new AxeBuilder({ page }).include("#content").analyze();
  expect(result.violations).toEqual([]);
});

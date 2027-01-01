// SPDX-License-Identifier: Apache-2.0
/**
 * An app, from the invitation to Send, as a person does it (S112-35), on the demo build. The shell, the
 * blocks and the start of a piece of work are tested each on their own; here they are seen together.
 *
 * The demo answers inside the page, so `window.__appWire` (see `src/mocks/apps.ts`) is where a call is
 * made slow, or its answer lost after the platform acted, and where every call is listed.
 *
 * `APPS_SHOTS=<folder>` also writes a picture of the six screens, light and dark, at each width.
 */
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect as base, test, type Page } from "@playwright/test";
import { appsBlocks as blocksEn } from "../src/lib/i18n/messages/appsBlocks.en";
import { appsBlocks as blocksFr } from "../src/lib/i18n/messages/appsBlocks.fr";
import { appsShell as shellEn } from "../src/lib/i18n/messages/appsShell.en";
import { appsShell as shellFr } from "../src/lib/i18n/messages/appsShell.fr";
import { appsStart as startEn } from "../src/lib/i18n/messages/appsStart.en";
import { appsStart as startFr } from "../src/lib/i18n/messages/appsStart.fr";

// The French words of the demo's partner (ADR 0241): each such line also carries `lang: fr-ok`.
// lang: fr-ok-file
const LANGUAGES = {
  en: {
    slug: "harbour-joinery",
    words: { ...shellEn, ...blocksEn, ...startEn },
    send: "Send",
    sent: "Sent",
    today: "Today",
    reminders: "Reminders",
    newQuote: "New quote",
    prepare: "Prepare the quote",
    message: "Message",
    client: "Client",
    notes: "Notes",
    prepared: "The quote is being prepared",
    heard: "Two rooms to paint, next week.",
    newText: "Could you settle this by Friday? Thank you.",
    customerName: "Madame Lefort",
  },
  fr: {
    slug: "menuiserie-du-port",
    words: { ...shellFr, ...blocksFr, ...startFr },
    send: "Envoyer", // lang: fr-ok
    sent: "Envoyé", // lang: fr-ok
    today: "Aujourd'hui", // lang: fr-ok
    reminders: "Relances", // lang: fr-ok
    newQuote: "Nouveau devis", // lang: fr-ok
    prepare: "Préparer le devis", // lang: fr-ok
    message: "Message",
    client: "Client",
    notes: "Notes",
    prepared: "Le devis est en préparation", // lang: fr-ok
    heard: "Deux pièces à peindre, la semaine prochaine.", // lang: fr-ok
    newText: "Pouvez-vous régler cela d'ici vendredi ? Merci.", // lang: fr-ok
    customerName: "Madame Lefort",
  },
} as const;
type Language = keyof typeof LANGUAGES;

const WIDTHS = [360, 390, 1280] as const;
const SHOTS = process.env.APPS_SHOTS;
// A loaded machine draws late; nothing here waits a fixed time for it.
const expect = base.configure({ timeout: 20_000 });

/** A press within 400 ms of what was just drawn is not taken (`READ_FIRST_MS`): a person reads first. */
const read = (page: Page) => page.waitForTimeout(450);

type Fault = { delay?: number; lose?: boolean };
type Call = { method: string; path: string; body: unknown; key: string | null };

/** Every request the page makes, and every call it asks of the demo, with the faults still to come. */
async function wire(page: Page) {
  const calls: Call[] = [];
  const requests: string[] = [];
  const faults: { match: RegExp; fault: Fault }[] = [];
  await page.exposeFunction("__appWire", (call: Call) => {
    calls.push(call);
    const at = faults.findIndex((f) => f.match.test(`${call.method} ${call.path}`));
    return at < 0 ? null : faults.splice(at, 1)[0]!.fault;
  });
  page.context().on("request", (request) => {
    const url = new URL(request.url());
    if (url.protocol !== "data:" && url.protocol !== "blob:") requests.push(url.host + url.pathname);
  });
  // A voice: the browser of a test has no microphone.
  await page.addInitScript(() => {
    class Recorder {
      static isTypeSupported = (type: string) => type.startsWith("audio/webm");
      state = "inactive";
      ondataavailable: ((event: { data: Blob }) => void) | null = null;
      onstop: (() => void) | null = null;
      start() {
        this.state = "recording";
      }
      stop() {
        this.state = "inactive";
        this.ondataavailable?.({ data: new Blob(["voice"], { type: "audio/webm" }) });
        setTimeout(() => this.onstop?.(), 0);
      }
    }
    Object.defineProperty(window, "MediaRecorder", { value: Recorder });
    Object.defineProperty(navigator.mediaDevices, "getUserMedia", {
      value: async () => ({ getTracks: () => [{ stop() {} }] }),
    });
  });
  return {
    calls,
    requests,
    fail(match: RegExp, ...list: Fault[]) {
      faults.push(...list.map((fault) => ({ match, fault })));
    },
    pending: () => faults.length,
  };
}

/** No sideways scroll, no serious fault of accessibility in either mode, no word of the console. */
async function check(page: Page, where: string) {
  await test.step(`check: ${where}`, async () => {
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-mode", scheme);
      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"])
        .analyze();
      expect(
        results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`),
        `${where}, ${scheme}`,
      ).toEqual([]);
    }
    const wide = await page.evaluate(() =>
      [document.documentElement, ...document.querySelectorAll("main, [role=dialog]")]
        .filter((element) => element.scrollWidth > element.clientWidth)
        .map((element) => `${element.tagName} ${element.scrollWidth} > ${element.clientWidth}`),
    );
    expect(wide, `${where}: sideways scroll`).toEqual([]);
    expect(await page.locator("body").innerText(), where).not.toMatch(
      /tranibor|workflow|work item|\bagent|\bgate\b|organi[sz]ation|\bconsole\b/i,
    );
  });
}

/** A picture of one screen, light and dark, for the eyes of whoever reviews. */
async function shoot(page: Page, name: string) {
  if (!SHOTS) return;
  const size = page.viewportSize()!;
  const language = await page.locator("html").getAttribute("lang");
  // The whole screen as one tall phone: a "full page" picture would draw the tabs across the middle of it.
  // A sheet belongs to the window as it is.
  await page.evaluate(() => window.scrollTo(0, 0));
  if ((await page.getByRole("dialog").count()) === 0) {
    const height = await page.evaluate(() => document.documentElement.scrollHeight);
    await page.setViewportSize({ width: size.width, height: Math.max(size.height, height) });
  }
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme, reducedMotion: "reduce" });
    await expect(page.locator("html")).toHaveAttribute("data-mode", scheme);
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.screenshot({
      path: join(SHOTS, `${name}-${language}-${size.width}-${scheme}.png`),
      scale: "device",
      animations: "disabled",
    });
  }
  await page.setViewportSize(size);
}

/** Two photos a phone could give: large PNGs, drawn here. */
async function photos(page: Page) {
  const drawn = await page.evaluate(() =>
    ["#b91c1c", "#1d4ed8"].map((colour) => {
      const canvas = document.createElement("canvas");
      canvas.width = 2400;
      canvas.height = 1600;
      const context = canvas.getContext("2d")!;
      context.fillStyle = colour;
      context.fillRect(0, 0, 2400, 1600);
      context.fillStyle = "#fef3c7";
      context.fillRect(500, 400, 900, 800);
      return canvas.toDataURL("image/png").split(",")[1]!;
    }),
  );
  return drawn.map((data, index) => ({
    name: `IMG_00${index + 1}.png`,
    mimeType: "image/png",
    buffer: Buffer.from(data, "base64"),
  }));
}

/** The whole path, in one page: the demo forgets what was done when the page is loaded again. */
async function walk(page: Page, language: Language) {
  const it = LANGUAGES[language];
  const t = it.words;
  const at = `/a/acme/${it.slug}`;
  const demo = await wire(page);
  const button = (name: string | RegExp) => page.getByRole("button", { name, exact: typeof name === "string" });
  const tab = (name: string) =>
    page.getByRole("navigation", { name: t["appsShell.tabs"] }).getByRole("link", { name });
  const heading = (name: string) => page.getByRole("heading", { level: 1, name });
  /** What the tab of the reminders says waits, as it is read aloud. */
  const waits = async (count: number) => {
    const said = t["appsShell.waiting"].replace("{count}", String(count));
    if (count > 0) await expect(tab(it.reminders)).toContainText(said);
    else await expect(tab(it.reminders)).not.toContainText(said.replace(String(count), ""));
  };

  await test.step("the invitation", async () => {
    await page.goto(`${at}/join#demo-invitation-token-000000`);
    await expect(button(t["appsShell.open"])).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("lang", language);
    // The token left the address before anything was pressed.
    expect(new URL(page.url()).hash).toBe("");
    expect(demo.calls.filter((c) => c.path.endsWith("/join"))).toEqual([]);
    await check(page, "invitation");
    await shoot(page, "1-invitation");
  });

  await test.step("Open, and the first tab", async () => {
    await button(t["appsShell.open"]).click();
    await expect(heading(it.today)).toBeVisible();
    await expect(tab(it.today)).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("article")).toHaveCount(1);
    await check(page, "first tab");
    await shoot(page, "2-today");
  });

  const card = (name: string) => page.getByRole("article", { name });
  const message = (name: string) => card(name).getByRole("textbox", { name: it.message });

  await test.step("Send on one card, with a slow answer", async () => {
    await tab(it.reminders).click();
    await expect(page.getByRole("article")).toHaveCount(5);
    await check(page, "reminders");
    await shoot(page, "3-reminders");

    const first = card("Camille Martin");
    await first.getByRole("button", { name: it.send, exact: true }).click();
    await expect(message("Camille Martin")).toBeVisible();
    await check(page, "a card's text opened");
    await read(page);
    demo.fail(/^POST .*\/items\/p-1\/decisions$/, { delay: 4000 });
    await first.getByRole("button", { name: t["appsBlocks.asWritten"].replace("{choice}", it.send) }).click();
    await expect(first.getByRole("status")).toHaveText(t["appsBlocks.sending"]);
    await shoot(page, "state-sending");
    await expect(first.getByRole("status")).toHaveText(it.sent);
    await expect(page.getByRole("article")).toHaveCount(4);
    await waits(4);
  });

  await test.step("change a text then Send, and the answer is lost", async () => {
    const second = card("Sacha Bernard");
    await second.getByRole("button", { name: it.send, exact: true }).click();
    await message("Sacha Bernard").fill(it.newText);
    const press = second.getByRole("button", {
      name: t["appsBlocks.withChanges"].replace("{choice}", it.send),
    });
    await read(page);
    // The press and its two retries: nobody knows whether it left.
    demo.fail(/^POST .*\/items\/p-2\/decisions$/, { lose: true }, { lose: true }, { lose: true });
    await press.click();
    await expect(second.getByRole("status")).toHaveText(t["appsBlocks.notSent"]);
    await expect(message("Sacha Bernard")).toHaveValue(it.newText);
    await check(page, "not sent");
    await shoot(page, "state-not-sent");
    await press.click();
    await expect(second.getByRole("status")).toHaveText(it.sent);
    await expect(page.getByRole("article")).toHaveCount(3);
    await waits(3);
    const presses = demo.calls.filter((c) => c.path.endsWith("/items/p-2/decisions"));
    expect(presses).toHaveLength(4);
    expect(new Set(presses.map((c) => c.key)).size, "one key for one decision").toBe(1);
    expect(presses[0]!.body).toMatchObject({ values: { message: it.newText } });
  });

  await test.step("Send all, with one removed", async () => {
    await button(t["appsBlocks.sendAll"].replace("{count}", "3")).click();
    const sheet = page.getByRole("dialog", { name: t["appsBlocks.sendAllTitle"] });
    await expect(sheet.getByRole("listitem")).toHaveCount(3);
    await sheet.getByRole("button", { name: t["appsBlocks.remove"].replace("{title}", "Charlie Faure") }).click();
    await expect(sheet.getByRole("listitem")).toHaveCount(2);
    await check(page, "send all");
    await shoot(page, "state-send-all");
    await read(page);
    await sheet.getByRole("button", { name: t["appsBlocks.sendCount"].replace("{count}", "2") }).click();
    await expect(sheet.getByRole("status")).toHaveText(
      t["appsBlocks.progress"].replace("{done}", "2").replace("{count}", "2"),
    );
    await check(page, "all sent");
    await sheet.getByRole("button", { name: t["appsBlocks.close"] }).click();
    await expect(page.getByRole("article")).toHaveCount(1);
    await expect(card("Charlie Faure")).toBeVisible();
    await waits(1);
    expect(demo.calls.filter((c) => c.path.endsWith("/decisions")).map((c) => c.path.split("/").at(-2))).toEqual(
      ["p-1", "p-2", "p-2", "p-2", "p-2", "p-3", "p-5"],
    );
  });

  await test.step("a new quote, with a dictated note and two photos", async () => {
    await tab(it.newQuote).click();
    await expect(heading(it.newQuote)).toBeVisible();
    await check(page, "new quote, empty");
    await page.getByRole("textbox", { name: it.client }).fill(it.customerName);
    await button(t["appsStart.dictate"]).click();
    await expect(button(/\(0:\d\d\)/)).toBeVisible();
    await check(page, "recording");
    await button(/\(0:\d\d\)/).click();
    await expect(page.getByRole("textbox", { name: it.notes })).toHaveValue(it.heard);
    await page.getByTestId("photos").setInputFiles(await photos(page));
    await expect(page.getByText(t["appsStart.uploaded"], { exact: true })).toHaveCount(2);
    await check(page, "new quote, filled");
    await shoot(page, "4-new-quote");

    // The platform starts the work and its answer is lost: pressing again starts no second one.
    demo.fail(/^POST .*\/starts$/, { delay: 1500, lose: true });
    await button(it.prepare).click();
    await expect(button(t["appsStart.sending"])).toBeDisabled();
    await expect(page.getByText(t["appsStart.notSent"])).toBeVisible();
    await expect(page.getByRole("textbox", { name: it.client })).toHaveValue(it.customerName);
    await check(page, "quote not sent");
    await shoot(page, "state-quote-not-sent");
    await button(it.prepare).click();
    await expect(page.getByRole("status").filter({ hasText: it.prepared })).toBeVisible();
    await expect(page.getByRole("textbox", { name: it.client })).toHaveValue("");
    const starts = demo.calls.filter((c) => c.path.endsWith("/starts"));
    expect(starts).toHaveLength(2);
    expect(starts[1]!.key).toBe(starts[0]!.key);
    await check(page, "being prepared");
    await shoot(page, "state-quote-prepared");

    await page.getByRole("link", { name: t["appsStart.see"].replace("{screen}", it.today) }).click();
    await expect(heading(it.today)).toBeVisible();
    await expect(card(it.customerName)).toHaveCount(1);
    await expect(card(it.customerName)).toContainText(t["appsBlocks.working"]);
    await check(page, "today, with the new quote");
  });

  await test.step("sign out", async () => {
    await page.getByRole("link", { name: t["appsShell.account"] }).click();
    await expect(button(t["appsShell.signOut"])).toBeVisible();
    await expect(page.getByText("owner@example.org")).toBeVisible();
    // The browser's name, as the invitation sent it: no English "on" in a French app.
    const joined = demo.calls.find((c) => c.path.endsWith("/join"))!.body as { device_name: string };
    expect(joined.device_name).toMatch(/^Chrome · (Linux|Windows|macOS|Android|iOS)$/);
    await expect(page.getByText(joined.device_name)).toBeVisible();
    await check(page, "account");
    await shoot(page, "5-account");
    await button(t["appsShell.signOut"]).click();
    await expect(page).toHaveURL(new RegExp(`${at}/sign-in$`));
    await expect(button(t["appsShell.sendCode"])).toBeVisible();
    await check(page, "sign in");
  });

  await test.step("sign in with a code", async () => {
    await page.getByRole("textbox", { name: t["appsShell.email"] }).fill("owner@example.org");
    await button(t["appsShell.sendCode"]).click();
    const code = page.getByRole("textbox", { name: t["appsShell.code"] });
    await expect(code).toBeFocused();
    await check(page, "the code");
    await shoot(page, "6-sign-in-code");
    await code.pressSequentially("123456");
    await expect(heading(it.today)).toBeVisible();
  });

  expect(demo.pending(), "every fault planned was met").toBe(0);
  return demo;
}

test.describe.configure({ timeout: 300_000 });

for (const width of WIDTHS) {
  test.describe(`${width} pixels`, () => {
    test.use({
      viewport: { width, height: width < 768 ? 780 : 900 },
      deviceScaleFactor: 2,
      hasTouch: width < 768,
      isMobile: width < 768,
    });
    for (const language of Object.keys(LANGUAGES) as Language[]) {
      test(`from the invitation to Send, in ${language}`, async ({ page }) => {
        await walk(page, language);
      });
    }
  });
}

test("the page makes no request outside the app's routes", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 780 });
  const { calls, requests } = await walk(page, "en");
  const host = new URL(baseURL!).host;
  const slug = LANGUAGES.en.slug;
  const asked = [...new Set(calls.map((c) => `${c.method} ${c.path.split("?")[0]}`))].sort();
  const fetched = [...new Set(requests)].sort();
  test.info().annotations.push({ type: "asked", description: [...asked, ...fetched].join("\n") });
  console.log(["the app's calls:", ...asked, "the browser's requests:", ...fetched].join("\n"));

  const call = new RegExp(`^[A-Z]+ /(me|public)/apps/acme/${slug}(/|$)`);
  expect(asked.filter((line) => !call.test(line))).toEqual([]);
  const file = new RegExp(
    `^${host.replaceAll(".", "\\.")}(/a/acme/${slug}(/|$)|/_next/|/api/v1/public/apps/acme/${slug}/(manifest|icon)$|/app-sw\\.js$)`,
  );
  expect(fetched.filter((line) => !file.test(line))).toEqual([]);
  // The list is the path's own, not an empty one.
  expect(asked).toContain(`POST /public/apps/acme/${slug}/join`);
  expect(asked).toContain(`POST /public/apps/acme/${slug}/sign-in`);
  expect(fetched).toContain(`${host}/a/acme/${slug}/join`);
});

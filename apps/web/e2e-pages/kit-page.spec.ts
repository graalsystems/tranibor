import { expect, test, type Frame, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

/**
 * The page kit in a real browser (S97-03, ADR 0309 §4): a page written as Ask's tool writes one, opened in the console
 * against the real API and its content host, under the page's own headers. It loads the kit from `/libs/`, renders a
 * React component written with `htm`, and is dressed by what the content host wrote after its doctype: the design
 * system's stylesheet (`.g-*` classes), Geist from `/libs/`, and the organisation's theme as `--g-*` variables.
 *
 * What decides: the component's state and effect ran, the classes applied, the variables are the theme's (`#rrggbb`,
 * where the stylesheet's own defaults are `oklch()`), the font a browser used is Geist and it came from `/libs/`, and
 * the page's policy refused nothing. Without `/libs/` in `font-src`, the three engines refuse the font (measured
 * 2026-12-17, ADR 0309's table).
 */
const ADMIN = "admin@northwind.dev";
const MARKER = "KITMARMOT";
const api = `http://localhost:${process.env.API_PORT ?? "8775"}`;
const content = `http://127.0.0.1:${process.env.API_PORT ?? "8775"}`;

interface Entry {
  name: string;
  file: string;
}
const manifest = JSON.parse(readFileSync(join(import.meta.dirname, "../../api/src/tranibor_api/content/libs/manifest.json"), "utf-8")) as {
  libraries: Entry[];
};
/** The kit a page written now names: the first of its name. */
const kit = manifest.libraries.find((entry) => entry.name === "kit")!.file;
const geist = manifest.libraries.find((entry) => entry.name === "@fontsource-variable/geist")!.file;

test.beforeEach(async ({ page }) => {
  await page.goto(`/api/v1/auth/login?as=${ADMIN}`);
});

let written = 0;
async function write(html: string): Promise<string> {
  const answer = await fetch(`${api}/e2e/pages`, {
    method: "POST",
    body: JSON.stringify({ name: `kit-${Date.now()}-${(written += 1)}`, title: "Quarterly figures", content: html }),
  });
  return ((await answer.json()) as { id: string }).id;
}

const inner = (page: Page): Frame | undefined => page.frames().find((frame) => frame.parentFrame()?.parentFrame() === page.mainFrame());
const textOf = (frame: Frame | undefined): Promise<string> =>
  Promise.race([
    frame?.evaluate(() => document.body?.innerText ?? "").catch(() => "") ?? Promise.resolve(""),
    new Promise<string>((done) => setTimeout(done, 3_000, "")),
  ]);

/** A page as a model writes one with the kit: a component with state and an effect, in the design system's classes. */
const PAGE = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Figures</title>
<script>window.refused = []; document.addEventListener("securitypolicyviolation", (e) => window.refused.push(e.violatedDirective + " " + e.blockedURI));</script>
</head><body><main id="app"></main>
<script src="/libs/${kit}"></script>
<script>
const { React, createRoot, html } = Kit;
function Figures() {
  const [shown, setShown] = React.useState("waiting");
  React.useEffect(() => setShown("${MARKER}"), []);
  return html\`<section class="g-card" id="card">
    <div class="g-stats"><div class="g-stat" id="stat">\${shown}</div></div>
    <button class="g-btn g-btn--primary" id="go" type="button">Go</button>
    <span class="g-badge g-badge--success">up</span>
  </section>\`;
}
createRoot(document.getElementById("app")).render(html\`<\${Figures} />\`);
</script></body></html>`;

test("a page renders a React component with htm, in Geist, with the design system's classes and the theme", async ({ page }) => {
  const policies: string[] = [];
  const fonts: { url: string; status: number }[] = [];
  page.on("response", (response) => {
    const url = response.url();
    if (url.startsWith(`${content}/p/`)) policies.push(response.headers()["content-security-policy"] ?? "");
    if (url.startsWith(`${content}/libs/`) && url.endsWith(".woff2")) fonts.push({ url, status: response.status() });
  });

  await page.goto(`/artifacts/${await write(PAGE)}`);
  await page.getByRole("button", { name: "Run the page" }).click();
  await expect(page.getByTestId("page-frame")).toBeVisible();
  // The effect ran: React rendered, then updated its state.
  await expect.poll(() => textOf(inner(page))).toContain(MARKER);
  const frame = inner(page)!;

  const seen = await frame.evaluate(async () => {
    await document.fonts.ready;
    const root = getComputedStyle(document.documentElement);
    const card = getComputedStyle(document.getElementById("card")!);
    const go = getComputedStyle(document.getElementById("go")!);
    const probe = document.createElement("i");
    probe.style.color = root.getPropertyValue("--g-primary").trim();
    document.body.append(probe);
    const primary = getComputedStyle(probe).color;
    return {
      kit: (window as unknown as { Kit: { version: string } }).Kit.version,
      primary: root.getPropertyValue("--g-primary").trim(),
      alias: root.getPropertyValue("--theme-primary").trim(),
      primaryAsRgb: primary,
      button: go.backgroundColor,
      cardRadius: card.borderTopLeftRadius,
      cardBorder: card.borderTopStyle,
      surfaceRadius: root.getPropertyValue("--g-radius-surface").trim(),
      family: getComputedStyle(document.body).fontFamily,
      geist: [...document.fonts].filter((face) => face.family.replaceAll('"', "") === "Geist Variable").map((face) => face.status),
      refused: (window as unknown as { refused: string[] }).refused,
    };
  });
  expect(seen.kit).toBe(kit.replace(/^kit-|\.js$/g, ""));
  // The theme, as the content host wrote it: hex, where the stylesheet's defaults are oklch().
  expect(seen.primary).toMatch(/^#[0-9a-f]{6}$/);
  expect(seen.alias).toBe(seen.primary);
  // The stylesheet's classes: a primary button wears the theme's primary, a card its radius and hairline.
  expect(seen.button).toBe(seen.primaryAsRgb);
  expect(seen.cardRadius).toBe(seen.surfaceRadius);
  expect(seen.cardBorder).toBe("solid");
  // Geist, loaded from `/libs/`, and nothing refused by the page's policy.
  expect(seen.family.replaceAll('"', "")).toMatch(/^Geist Variable,/);
  expect(seen.geist).toContain("loaded");
  expect(seen.refused).toEqual([]);
  expect(fonts).toContainEqual({ url: `${content}/libs/${geist}`, status: 200 });

  // All of it under the page's headers, which name `/libs/` for fonts and nothing more.
  expect(policies.length).toBeGreaterThan(0);
  for (const policy of policies) {
    expect(policy).toContain("sandbox allow-scripts");
    expect(policy).toContain(`font-src data: ${content}/libs/;`);
    expect(policy).toContain("connect-src 'none'");
  }
});

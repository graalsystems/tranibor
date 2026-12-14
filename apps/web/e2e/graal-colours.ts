import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import type { Page } from "@playwright/test";

/**
 * The design system's own colours (`@graalsystems/tokens`), for the journeys that check what the console wears
 * by default: the console no longer owns a palette to copy the numbers from, so they are read from the
 * package, and a patch release of the design system cannot turn a journey red by changing a shade.
 */
const require = createRequire(import.meta.url);

export const DEFAULTS = JSON.parse(readFileSync(require.resolve("@graalsystems/tokens/defaults.json"), "utf8")) as Record<
  "dark" | "light",
  Record<string, string>
>;

const TOKENS = readFileSync(require.resolve("@graalsystems/tokens/tokens.css"), "utf8");

/** The dark `--g-primary` of `tokens.css`, the colour the console wears with no theme (as the stylesheet writes it). */
export const DEFAULT_PRIMARY = /:root,\s*\[data-mode="dark"\]\s*\{[^}]*?--g-primary:\s*([^;]+);/.exec(TOKENS)![1]!;

/** `#rrggbb` as `rgb(r, g, b)`. */
export const rgb = (hex: string): string => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  return `rgb(${r}, ${g}, ${b})`;
};

const PAINTED = `(value) => {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 1;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#000";
  ctx.fillStyle = value;
  ctx.fillRect(0, 0, 1, 1);
  const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
  return "rgb(" + r + ", " + g + ", " + b + ")";
}`;

/**
 * A colour as the browser paints it, as `rgb(r, g, b)`. The computed style of an `oklch()` (or of a `var()`
 * that resolves to one) is written `oklch()` here and `lab()` there; the pixel it paints is the same.
 */
export const painted = (page: Page, colour: string): Promise<string> =>
  page.evaluate(`(${PAINTED})(${JSON.stringify(colour)})`) as Promise<string>;

/** What the page paints for the body's background: the one reading of "the console's page colour". */
export const bodyBackground = async (page: Page): Promise<string> =>
  painted(page, await page.evaluate(() => getComputedStyle(document.body).backgroundColor));

// @vitest-environment node
/**
 * The console's contrast budget (ADR 0043), mode by mode, now the design system's (`@graalsystems/theme`).
 *
 * The colours are no longer the console's: the budget (`budget.json`, WCAG ratios on every text role over
 * every surface, borders at 3:1, focus, the categorical hues, colour-blind distances) is evaluated by
 * `validate()`. This test holds the console to it: the theme it serves by default, and every sample
 * theme its demo build serves, pass `validate()` with the console's asset prefix; and a theme that
 * breaks the budget is refused, so the check cannot become a no-op without this test turning red.
 * Axe does not measure the contrast of borders or focus: the budget does.
 */
import { effectiveTokens, hasErrors, validate, type ResolvedTheme } from "@graalsystems/theme";
import { contrastRatio, oklchToSrgb, parseColor } from "@graalsystems/tokens/color";
import { describe, expect, it } from "vitest";
import { DEFAULT_SERVED_THEME, type ServedTheme } from "@/lib/served-theme";
import { SAMPLE_ORG_THEMES, SAMPLE_THEME } from "@/mocks/theme-sample";

const rgb = (colour: string) => oklchToSrgb(parseColor(colour));
const OPTIONS = { assetPrefix: "/api/v1/" } as const;
const resolved = (theme: ServedTheme) => theme as unknown as ResolvedTheme;
const errors = (theme: ServedTheme) => validate(resolved(theme), OPTIONS).filter((v) => v.severity === "error");

describe("the themes the console serves hold the design system's budget", () => {
  it("the default theme (the design system's own colours, nothing overridden) is valid", () => {
    expect(errors(DEFAULT_SERVED_THEME)).toEqual([]);
  });

  it.each([["sample", SAMPLE_THEME], ...Object.entries(SAMPLE_ORG_THEMES)])("the demo theme %s is valid", (_name, theme) => {
    expect(errors(theme)).toEqual([]);
  });

  it("a theme that makes the secondary text unreadable on the page is refused", () => {
    const bad: ServedTheme = {
      ...DEFAULT_SERVED_THEME,
      tokens: { dark: { "muted-foreground": "#0d0e11" }, light: {} },
    };
    const violations = validate(resolved(bad), OPTIONS);
    expect(hasErrors(violations)).toBe(true);
    expect(violations.some((v) => v.id.startsWith("budget."))).toBe(true);
  });

  it("an asset outside /api/v1/ is refused", () => {
    const bad: ServedTheme = { ...DEFAULT_SERVED_THEME, logo: "/elsewhere/logo.svg" };
    expect(hasErrors(validate(resolved(bad), OPTIONS))).toBe(true);
  });
});

describe.each(["dark", "light"] as const)("the console's reading contrast on the default theme, in %s", (mode) => {
  const colours = effectiveTokens(resolved(DEFAULT_SERVED_THEME), mode);
  const ratio = (fg: string, bg: string) => contrastRatio(rgb(colours[fg]!), rgb(colours[bg]!));
  const BACKGROUNDS = ["background", "surface-1", "sidebar", "surface-2"];

  it("text and secondary text read on every background the console paints (4.5:1)", () => {
    for (const bg of BACKGROUNDS) {
      for (const fg of ["foreground", "muted-foreground", "primary-text"]) {
        expect(ratio(fg, bg), `${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("a control's border and the focus ring can be seen (3:1)", () => {
    for (const bg of ["background", "surface-1"]) {
      expect(ratio("input", bg), `input on ${bg}`).toBeGreaterThanOrEqual(3);
      expect(ratio("ring", bg), `ring on ${bg}`).toBeGreaterThanOrEqual(3);
    }
  });

  it("the text of a solid action passes AA, at rest and on hover", () => {
    expect(ratio("primary-foreground", "primary")).toBeGreaterThanOrEqual(4.5);
    expect(ratio("primary-foreground", "primary-hover")).toBeGreaterThanOrEqual(4.5);
  });

  it("each status and categorical hue reads on its own tint (4.5:1)", () => {
    const tones = ["success", "info", "warning", "danger", "scheduled", "neutral", "agent"];
    const hues = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => `cat-${n}`);
    for (const tone of [...tones, ...hues]) {
      expect(ratio(`${tone}-text`, `${tone}-subtle`), `${tone}-text on ${tone}-subtle`).toBeGreaterThanOrEqual(4.5);
    }
  });
});

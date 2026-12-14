// @vitest-environment node
import { describe, expect, it } from "vitest";
import { DEFAULT_SERVED_THEME, safeAsset, sanitizeTheme, themeCss, type ServedTheme } from "@/lib/served-theme";
import { SAMPLE_THEME } from "@/mocks/theme-sample";

const theme = (over: Partial<ServedTheme>): ServedTheme => ({ ...DEFAULT_SERVED_THEME, ...over });

/** The rules of a minified stylesheet, one per element of the array. */
const rules = (css: string): string[] => css.split(/(?<=\})/).filter(Boolean);
/** The theme as `GET /theme` serves it, then the second wall, then the stylesheet. */
const wall = (served: unknown): string => themeCss(sanitizeTheme(served));

describe("the CSS of a served theme (S39-03b)", () => {
  it("is empty for the default theme: the console looks as it always did", () => {
    expect(themeCss(DEFAULT_SERVED_THEME)).toBe("");
  });

  it("puts dark overrides under :not([data-mode=light]) and light ones under [data-mode=light]", () => {
    const css = themeCss(theme({ tokens: { dark: { primary: "#112233" }, light: { primary: "#445566" } } }));
    const [darkRule, lightRule] = rules(css);
    // `toCss` also writes the dark palette for a nested dark element that carries no theme of its own.
    expect(darkRule).toMatch(
      /^:root:root:not\(\[data-mode="light"\]\),:root:root \[data-mode="dark"\]:not\(\[data-theme\]\)\{/,
    );
    expect(darkRule).toContain("--g-primary:#112233");
    expect(lightRule).toMatch(/^:root:root\[data-mode="light"\],:root:root \[data-mode="light"\]:not\(\[data-theme\]\),/);
    expect(lightRule).toContain("--g-primary:#445566");
    // A dark override can never sit in the light rule, nor the reverse.
    expect(darkRule).not.toContain("#445566");
    expect(lightRule).not.toContain("#112233");
  });

  it("re-derives what depends on an overridden role (the subtle tint follows the primary)", () => {
    const css = themeCss(theme({ tokens: { dark: { primary: "#112233" }, light: {} } }));
    expect(css).toContain("--g-primary-subtle:");
    expect(css).toContain("--g-primary-hover:");
  });

  it("emits a served categorical hue: role names may hold digits since ADR 0120 (S55-01b)", () => {
    const css = themeCss(theme({ tokens: { dark: { "cat-1-text": "#9eb1ff" }, light: {} } }));
    expect(css).toContain("--g-cat-1-text:#9eb1ff");
  });

  it("accepts both colour forms of the design system: #rrggbb and oklch(L C H)", () => {
    const css = themeCss(theme({ tokens: { dark: { primary: "oklch(0.56 0.19 281)" }, light: {} } }));
    expect(css).toContain("--g-primary:oklch(0.56 0.19 281)");
  });

  it("drops values that are not a colour of the schema and role names that are not roles", () => {
    const css = themeCss(
      theme({
        tokens: {
          dark: {
            primary: "red",
            "primary-hover": "var(--x)",
            "primary-subtle": "#fff",
            foreground: "#123456;}body{display:none",
            "success);}body{x:": "#123456",
            "warning-text": "#abcdef",
          } as ServedTheme["tokens"]["dark"],
          light: {},
        },
      }),
    );
    expect(css).toContain("--g-warning-text:#abcdef");
    // The whole palette is written now (`--g-ansi-red`, `#000` in a `color-mix`): what must be absent is what
    // was sent, not a word that also occurs in a role name.
    const sent = ["--g-primary:red", "--g-primary-hover:var(--x)", "--g-primary-subtle:#fff;", "body{", "display:none", "#123456"];
    for (const dropped of sent) {
      expect(css, dropped).not.toContain(dropped);
    }
    expect(css).toContain("--g-primary:oklch(0.56 0.19 281)");
  });

  it("emits @font-face with font-display: swap and wires the title role", () => {
    const css = themeCss(SAMPLE_THEME);
    expect(css).toContain(
      '@font-face{font-family:"Sample Serif";src:url("/api/v1/mock-theme-assets/sample-serif.woff2") format("woff2");font-weight:300;font-style:normal;font-display:swap}',
    );
    expect(css).toContain('--g-font-title:"Sample Serif",var(--g-font-sans)');
    expect(css).toContain("--g-font-title-weight:300");
  });

  it("drops a family that could close the rule, and a face from another origin", () => {
    const css = wall({
      ...DEFAULT_SERVED_THEME,
      fonts: {
        title: {
          family: 'Geist";}body{',
          weight: 300,
          faces: [{ src: "/api/v1/a.woff2", weight: 300, style: "normal" }],
        },
        sans: {
          family: "Fine",
          weight: 400,
          faces: [
            { src: "https://evil.example/x.woff2", weight: 400, style: "normal" },
            { src: "/api/v1/../x.woff2", weight: 400, style: "normal" },
          ],
        },
      },
    });
    expect(css).toBe("");
  });

  it("emits the radii as the design system's variables, bounded", () => {
    const css = themeCss(theme({ radius: { control: 0, surface: 0 } }));
    expect(css).toContain("--g-radius-control:0px");
    expect(css).toContain("--g-radius-surface:0px");
    expect(themeCss(theme({ radius: { control: 99, surface: -1 } }))).toBe("");
  });

  it("emits the pill radius on its own variable, bounded to 0..999 (S39-03d)", () => {
    expect(themeCss(theme({ radius: { pill: 0 } }))).toContain("--g-radius-pill:0px");
    expect(themeCss(theme({ radius: { pill: 999 } }))).toContain("--g-radius-pill:999px");
    // Absent, or out of bounds: the default round pill stays (`toCss` writes it, at 9999px), and the other radii
    // are not touched.
    expect(themeCss(theme({ radius: { control: 2 } }))).toContain("--g-radius-pill:9999px");
    expect(themeCss(theme({ radius: { pill: 1000 } }))).toBe("");
    expect(themeCss(theme({ radius: { pill: -1 } }))).toBe("");
    expect(themeCss(theme({ radius: { pill: 0 } }))).toContain("--g-radius-control:6px");
  });

  it("sets the sans font on the design system's variable", () => {
    const css = themeCss(
      theme({
        fonts: { sans: { family: "Fine", weight: 400, faces: [{ src: "/api/v1/f.woff2", weight: 400, style: "normal" }] } },
      }),
    );
    expect(css).toContain('--g-font-sans:"Fine",ui-sans-serif');
  });
});

describe("a theme in the former vocabulary (before the graal design system)", () => {
  const former = {
    id: "old",
    product_name: "Old",
    default_mode: "dark",
    tokens: {
      dark: { accent: "#112233", "accent-strong": "#abcdef", surface: "#010203", ink: "#f0f0f0", focus: "#aabbcc", sidebar: "#0a0b0c" },
      light: { accent: "#445566" },
    },
  };

  it("has its roles renamed to the graal ones, so an API that has not moved yet still themes the console", () => {
    const css = wall(former);
    expect(css).toContain("--g-primary:#112233");
    expect(css).toContain("--g-primary-text:#abcdef");
    expect(css).toContain("--g-background:#010203");
    expect(css).toContain("--g-foreground:#f0f0f0");
    expect(css).toContain("--g-ring:#aabbcc");
    expect(css).toContain("--g-primary:#445566");
    expect(css).not.toContain("--g-accent");
  });

  it("is not renamed once it says it is in the graal vocabulary: `accent` is then no role at all", () => {
    const css = wall({ ...former, schema_version: 1 });
    expect(css).not.toContain("#112233");
    expect(css).not.toContain("#445566");
    // The roles that are the same in both vocabularies are kept.
    expect(css).toContain("--g-sidebar:#0a0b0c");
  });
});

describe("what the console accepts from the API at all", () => {
  it("only same-origin /api/v1 assets", () => {
    expect(safeAsset("/api/v1/theme/x.svg")).toBe("/api/v1/theme/x.svg");
    for (const bad of ["https://x/y", "//x/y", "/api/v1/../y", "/other/y", "/api/v1/a b", 3, undefined]) {
      expect(safeAsset(bad)).toBeUndefined();
    }
  });

  it("falls back to the default theme for anything that is not a theme", () => {
    for (const bad of [null, "x", 3, {}, { id: "x" }, { id: "x", product_name: " ", tokens: {} }]) {
      expect(sanitizeTheme(bad)).toEqual(DEFAULT_SERVED_THEME);
    }
  });

  it("keeps only the roles the design system lets a theme override", () => {
    const clean = sanitizeTheme({
      ...SAMPLE_THEME,
      tokens: { dark: { primary: "#112233", overlay: "#000000", "--x": "#000000", constructor: "#000000" }, light: {} },
    });
    expect(clean.tokens.dark).toEqual({ primary: "#112233" });
  });

  it("keeps the name, bounded, the mode, the footer and safe assets only", () => {
    const clean = sanitizeTheme({
      ...SAMPLE_THEME,
      product_name: "x".repeat(60),
      logo: "https://evil/x.svg",
      footer: { text: "y".repeat(300) },
    });
    expect(clean.product_name).toHaveLength(40);
    expect(clean.logo).toBeUndefined();
    expect(clean.favicon).toBe(SAMPLE_THEME.favicon);
    expect(clean.footer?.text).toHaveLength(200);
    expect(clean.default_mode).toBe("light");
  });
});

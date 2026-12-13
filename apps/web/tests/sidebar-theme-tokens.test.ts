// @vitest-environment node
/**
 * S91-31: the tiles menu (ADR 0259) takes every radius from a theme token, never a literal, and
 * the tokens derive from the radius scale a served theme sets.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { themeCss } from "@/lib/served-theme";

const read = (f: string) => readFileSync(join(__dirname, "..", "src", f), "utf8");

describe("the tiles menu follows the theme", () => {
  it("writes no literal radius in the sidebar and the navigation", () => {
    for (const file of ["components/shell/sidebar.tsx", "components/shell/navigation.tsx"]) {
      expect(read(file), file).not.toMatch(/rounded-\[/);
    }
  });

  it("uses the named tokens", () => {
    expect(read("components/shell/sidebar.tsx")).toContain("rounded-panel");
    expect(read("components/shell/navigation.tsx")).toContain("rounded-nav-item");
    expect(read("components/shell/navigation.tsx")).toContain("rounded-tile");
  });

  it("derives the tokens from the design system's scale, keeping today's look as the default and the ceiling", () => {
    // The compat layer of `@graalsystems/tailwind` declares them: the surface radius (`--g-radius-surface`) drives them.
    const compat = readFileSync(join(__dirname, "..", "node_modules/@graalsystems/tailwind/compat/tranibor.css"), "utf8");
    expect(compat).toContain("--radius-panel: min(14px, calc(var(--g-radius-surface) * 7 / 3))");
    expect(compat).toContain("--radius-nav-item: min(9px, calc(var(--g-radius-surface) * 3 / 2))");
    expect(compat).toContain("--radius-tile: min(7px, calc(var(--g-radius-surface) * 7 / 6))");
    // And the console's stylesheet imports that layer (and declares no scale of its own to drift from it).
    const css = read("app/globals.css");
    expect(css).toContain('@import "@graalsystems/tailwind/compat/tranibor.css";');
    expect(css).not.toMatch(/--radius-(panel|nav-item|tile)\s*:/);
  });

  it("a theme that squares the surfaces sets the scale the tokens derive from", () => {
    const css = themeCss({
      id: "x", product_name: "X", default_mode: "light", tokens: { dark: {}, light: {} },
      radius: { control: 0, surface: 0, pill: 0 },
    });
    expect(css).toContain("--g-radius-surface:0px");
    expect(css).toContain("--g-radius-control:0px");
  });
});

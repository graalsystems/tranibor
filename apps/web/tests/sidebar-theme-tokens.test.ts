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

  it("derives the tokens from the scale, keeping today's look as the default and the ceiling", () => {
    const css = read("app/globals.css");
    expect(css).toContain("--radius-panel: min(14px, calc(var(--radius-xl) * 7 / 3))");
    expect(css).toContain("--radius-nav-item: min(9px, calc(var(--radius-lg) * 3 / 2))");
    expect(css).toContain("--radius-tile: min(7px, calc(var(--radius-md) * 7 / 6))");
  });

  it("a theme that squares the surfaces sets the scale the tokens derive from", () => {
    const css = themeCss({
      id: "x", product_name: "X", default_mode: "light", tokens: { dark: {}, light: {} },
      radius: { control: 0, surface: 0, pill: 0 },
    });
    for (const name of ["md", "lg", "xl"]) expect(css).toContain(`--radius-${name}:0px`);
  });
});

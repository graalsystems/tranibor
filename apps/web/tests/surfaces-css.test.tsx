// SPDX-License-Identifier: Apache-2.0
import { render } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";

/**
 * The design system's opt-in surfaces (`.aurora`, `.aurora-soft`, `.grain`, `.card-offset`), in the console's
 * interim copy until `@graalsystems/tailwind` 0.2.0 is published (`src/styles/surfaces.css`): the same classes
 * and variables, written with the design system's roles only, so a served theme recolours them. The console
 * wears them on its standalone sign-in pages only (product owner, 2026-12-17), not on its own cards and headers.
 */
vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

import { PageHeader } from "@/components/page-header";
import { SignInCard } from "@/components/sign-in-frame";
import { Card } from "@/components/ui";

const SRC = join(import.meta.dirname, "../src");
const read = (path: string) => readFileSync(join(SRC, path), "utf8");
const surfaces = read("styles/surfaces.css");
const uncommented = (css: string) => css.replace(/\/\*[\s\S]*?\*\//g, "");
/** The innermost rules, comments removed, as `selector → body`. */
function rules(css: string): Map<string, string> {
  const found = new Map<string, string>();
  for (const [, selector, body] of uncommented(css).matchAll(/([^{}]+)\{([^{}]*)\}/g))
    found.set(selector!.trim().replace(/\s+/g, " "), body!.trim().replace(/\s+/g, " "));
  return found;
}

describe("the surfaces' stylesheet (interim copy of the design system's)", () => {
  it("declares the design system's four classes, in its components layer", () => {
    const selectors = [...rules(surfaces).keys()];
    for (const name of [".aurora", ".aurora-soft", ".grain", ".grain::after", ".card-offset"])
      expect(selectors, name).toContain(name);
    expect(uncommented(surfaces)).toMatch(/@layer components \{/);
  });

  it("writes no colour: roles (`--g-*`) mixed with color-mix() only", () => {
    const css = uncommented(surfaces).replace(/url\("data:[^"]*"\)/g, "url()");
    expect(css).not.toMatch(/#[0-9a-f]{3,8}\b/i);
    expect(css).not.toMatch(/\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(/i);
    expect(css).not.toMatch(/:\s*(?:white|black|red|blue|green|gray|grey)\b/i);
    const variables = new Set([...css.matchAll(/var\((--[a-z0-9-]+)/g)].map((m) => m[1]!));
    expect([...variables].filter((v) => !/^--(g|aurora|card-offset)-/.test(v))).toEqual([]);
    for (const [role, share] of [["--g-ansi-magenta", 40], ["--g-ansi-cyan", 30]] as const)
      expect(css).toMatch(new RegExp(`color-mix\\(\\s*in oklch,\\s*var\\(${role}\\) calc\\(${share}% \\*`));
    expect(css).toContain("var(--g-surface-tint, var(--g-night-tint, var(--g-primary)))");
  });

  it("speaks the design system's variables: light mode, the soft modifier, the shadow's distance", () => {
    const all = rules(surfaces);
    expect(all.get('[data-mode="light"] .aurora')).toContain("--aurora-strength: 0.4");
    expect(all.get(".aurora-soft")).toContain("--aurora-scale: 0.4");
    expect(all.get(".aurora")).toContain("var(--aurora-scale, 1)");
    const card = all.get(".card-offset") ?? "";
    expect(card).toContain("--card-offset-shadow: var(--card-offset-distance, 6px) var(--card-offset-distance, 6px) 0 0");
    expect(card).toContain("box-shadow: var(--card-offset-shadow)");
    expect(all.get("@property --card-offset-shadow")).toContain("inherits: false");
  });

  it("is imported by the console after its own theme", () => {
    const globals = read("app/globals.css");
    const theme = globals.indexOf('@import "../styles/theme.css"');
    const own = globals.indexOf('@import "../styles/surfaces.css"');
    expect(theme).toBeGreaterThan(-1);
    expect(own).toBeGreaterThan(theme);
  });

  it("a raised card that carries the offset shadow shows it: the unlayered `.raised` composes it", () => {
    expect(rules(read("styles/theme.css")).get(".raised")).toContain(
      "box-shadow: var(--card-offset-shadow, 0 0 transparent), var(--tranibor-shadow-raised)",
    );
  });
});

describe("where the console wears them: the sign-in card, and nothing inside the console", () => {
  it("the sign-in card is raised, with the offset shadow", () => {
    const { container } = render(<SignInCard title="Sign in">x</SignInCard>);
    expect(container.querySelector("section")).toHaveClass("raised", "card-offset");
  });

  it("a console card and a page's header carry none of them", () => {
    const { container } = render(
      <>
        <Card title="Spend">x</Card>
        <PageHeader title="Projects" />
      </>,
    );
    for (const name of ["aurora", "aurora-soft", "grain", "card-offset"])
      expect(container.querySelector(`.${name}`), name).toBeNull();
  });
});

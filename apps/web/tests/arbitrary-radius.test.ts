// @vitest-environment node
/**
 * An organisation theme sets the radii (`--radius-*`, `--radius-pill`; S39-03d). An arbitrary radius
 * (`rounded-[1.25rem]`, `rounded-t-[...]`, `rounded-tl-[...]`) is a constant the theme cannot reach: it
 * leaves a round box in a console the theme squared. Use `rounded` (control), `rounded-md|lg|xl`
 * (surface), `rounded-panel` or `rounded-pill`. The only exceptions are listed below, each with its reason.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(__dirname, "..", "src");

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "mocks" ? [] : sources(path);
    return /\.(tsx?|css)$/.test(name) ? [path] : [];
  });
}

const ARBITRARY = /\brounded(?:-[a-z]{1,2})?-\[[^\]]*\]/g;

/** Arbitrary radii allowed per file, and why a theme radius would be wrong there. */
const ON_PURPOSE: Record<string, { count: number; what: string }> = {
  "components/effort-gauge.tsx": {
    count: 1,
    what: "1 px bars of a 3 px wide gauge: a theme radius (>= 4 px) would round them into pills",
  },
  // TODO(S63-101): the user's bubble in ask-thread.tsx is `rounded-[1.125rem]`; S63-101 (the change that owns
  // that file) turns it into `rounded-xl` and removes this entry (the guard fails if it is forgotten).
  "components/ask/ask-thread.tsx": { count: 1, what: "the user's bubble, to be moved to a theme utility" },
};

describe("no radius that ignores the theme", () => {
  it("allows arbitrary `rounded-[...]` only where listed", () => {
    const found: Record<string, number> = {};
    for (const file of sources(SRC)) {
      const count = (readFileSync(file, "utf8").match(ARBITRARY) ?? []).length;
      if (count > 0) found[relative(SRC, file)] = count;
    }
    expect(found).toEqual(Object.fromEntries(Object.entries(ON_PURPOSE).map(([f, e]) => [f, e.count])));
  });
});

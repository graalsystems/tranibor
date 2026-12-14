// @vitest-environment node
/**
 * Three names of the console's former palette mean something else in the design system's preset, so
 * `@graalsystems/tailwind/compat/tranibor.css` deliberately does not alias them and the migration renamed them
 * in the code (a silent alias would have repainted the page wrongly):
 *
 * - `accent*`: the console's ACTION colour; in the preset `accent` is the neutral highlight of a menu row
 *   (surface 3). The action is `primary*` now (`accent-strong` is `primary-text`, `-soft` is
 *   `primary-subtle`, `-ink` is `primary-foreground`).
 * - `text-danger`, `text-info`: red and blue as TEXT; in the preset `danger` and `info` are the solid
 *   fills. The text is `danger-text` and `info-text`.
 *
 * `utility-colours.test.ts` only catches a name that exists nowhere; `accent-soft` and a bare `text-danger`
 * do exist in the preset, with another meaning, so they need this guard. `bg-danger` and `bg-info` (a
 * solid dot) are the preset's meaning and are fine.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const ROOT = join(import.meta.dirname, "..", "src");

function files(directory: string): string[] {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(tsx?|css)$/.test(name) ? [path] : [];
  });
}

const PROPERTIES =
  "bg|text|border-[xytrbles]|border|ring|outline|fill|stroke|divide|decoration|accent|caret|placeholder|from|via|to|shadow";
const FORMER = new RegExp(
  `(?<![\\w-])(?:[\\w\\[\\]&>*():=-]+:)*(?:${PROPERTIES})-(?:accent(?:-(?:strong|soft|ink|line|hover))?|danger|info)(?:/\\d+)?(?![\\w-])`,
  "g",
);

/** The classes of a source written in the former vocabulary (a solid `bg-`, `border-` of danger/info are not). */
export function formerNames(source: string): string[] {
  return [...source.matchAll(FORMER)].map((m) => m[0]).filter((cls) => !/(?:^|:)(?:bg|border(?:-[xytrbles])?|ring|outline)-(?:danger|info)(?:\/\d+)?$/.test(cls));
}

describe("the console's code is in the design system's colour vocabulary", () => {
  it("the detector sees the former action names and the former text names, and nothing else", () => {
    const source =
      'className="bg-accent-soft hover:border-accent-line text-accent-strong text-danger text-info ' +
      'bg-danger border-info-line bg-info-soft text-danger-text bg-primary-subtle text-accent-foreground"';
    expect(formerNames(source)).toEqual([
      "bg-accent-soft",
      "hover:border-accent-line",
      "text-accent-strong",
      "text-danger",
      "text-info",
    ]);
  });

  it("no class of the console uses accent*, text-danger or text-info", () => {
    const faults = files(ROOT).flatMap((path) =>
      formerNames(readFileSync(path, "utf8")).map((cls) => `${relative(ROOT, path)}: ${cls}`),
    );
    expect(faults).toEqual([]);
  });
});

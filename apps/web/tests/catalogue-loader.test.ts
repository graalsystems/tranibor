// SPDX-License-Identifier: Apache-2.0
// @vitest-environment node
/**
 * The French message modules ship without their keys (#2717, ADR 0274): the bundler runs
 * `scripts/catalogue-loader.mjs` on `lib/i18n/messages/*.fr.ts`. Every module, once indexed and loaded,
 * is the same record as its source, the build is told to run the loader, and a module the loader does
 * not recognise is refused rather than shipped wrong.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";
import { afterEach, describe, expect, it, vi } from "vitest";
import { indexCatalogue } from "../scripts/catalogue-loader.mjs";

const WEB = join(import.meta.dirname, "..");
const MESSAGES = join(WEB, "src/lib/i18n/messages");

/** Runs the indexed module as the browser would, its English import served by the real English module. */
function load(code: string, english: Record<string, unknown>): Record<string, unknown> {
  const js = ts.transpileModule(code, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports: Record<string, unknown> = {};
  new Function("exports", "require", js)(exports, () => english);
  return exports;
}

const AREAS = readdirSync(MESSAGES)
  .filter((name) => name.endsWith(".fr.ts"))
  .map((name) => name.replace(/\.fr\.ts$/, ""));

describe("the French message modules without their keys", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("covers every area", () => {
    expect(AREAS.length).toBeGreaterThanOrEqual(9);
  });

  it.each(AREAS)("%s: the indexed module is the same record, and names no key", async (area) => {
    const source = readFileSync(join(MESSAGES, `${area}.fr.ts`), "utf8");
    const englishSource = readFileSync(join(MESSAGES, `${area}.en.ts`), "utf8");
    const english = (await import(`../src/lib/i18n/messages/${area}.en.ts`)) as Record<string, unknown>;
    const french = (await import(`../src/lib/i18n/messages/${area}.fr.ts`)) as Record<string, Record<string, string>>;

    const code = indexCatalogue(source, englishSource);
    expect(load(code, english)[area]).toEqual(french[area]);
    for (const key of Object.keys(french[area]!)) expect(code).not.toContain(`"${key}"`);
  });

  it("refuses a French key the English module lacks", () => {
    const english = 'export const demo = {\n  "demo.one": "One",\n} as const;\n';
    const french =
      'import type { demo as english } from "./demo.en";\n\n' +
      'export const demo: Record<keyof typeof english, string> = {\n  "demo.two": "Deux", // lang: fr-ok\n};\n';
    expect(() => indexCatalogue(french, english)).toThrow(/demo\.two/);
  });

  it("refuses a module that is not a French message module", () => {
    expect(() => indexCatalogue("export const x = 1;\n", "")).toThrow(/import type/);
  });

  it("the build runs the loader on the French message modules", async () => {
    vi.resetModules();
    const config = (await import("../next.config.mjs")).default as {
      turbopack?: { rules?: Record<string, { loaders?: string[]; condition?: { path?: RegExp } }> };
    };
    const rule = config.turbopack?.rules?.["*.fr.ts"];
    expect(rule?.loaders).toEqual(["./scripts/catalogue-loader.mjs"]);
    expect(rule?.condition?.path?.test(join(MESSAGES, "agents.fr.ts"))).toBe(true);
    expect(rule?.condition?.path?.test(join(WEB, "src/lib/i18n/fr.ts"))).toBe(false);
  });
});

// SPDX-License-Identifier: Apache-2.0
// @vitest-environment node
/**
 * The message modules ship shorter than they are written (#2717, ADR 0274): the bundler runs
 * `scripts/catalogue-loader.mjs` on them. Every module, once rewritten and loaded, is the same record as
 * its source, the build is told to run the loader, and a module the loader does not recognise is refused
 * rather than shipped wrong.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";
import { afterEach, describe, expect, it, vi } from "vitest";
import catalogueLoader, { groupCatalogue, indexCatalogue } from "../scripts/catalogue-loader.mjs";

const WEB = join(import.meta.dirname, "..");
const MESSAGES = join(WEB, "src/lib/i18n/messages");

/** Runs a rewritten module as the browser would, its imports served by the real modules. */
function load(
  code: string,
  imports: Record<string, unknown> | ((path: string) => unknown),
): Record<string, unknown> {
  const js = ts.transpileModule(code, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports: Record<string, unknown> = {};
  new Function("exports", "require", js)(exports, typeof imports === "function" ? imports : () => imports);
  return exports;
}

const AREAS = readdirSync(MESSAGES)
  .filter((name) => name.endsWith(".fr.ts"))
  .map((name) => name.replace(/\.fr\.ts$/, ""));

const ENGLISH = [
  { name: "en", path: join(WEB, "src/lib/i18n/en.ts") },
  ...AREAS.map((area) => ({ name: area, path: join(MESSAGES, `${area}.en.ts`) })),
];

describe("the English message modules with their prefixes shared", () => {
  it.each(ENGLISH)("$name: the grouped module is the same record, in the same order", async ({ name, path }) => {
    const modules = new Map<string, unknown>();
    for (const area of AREAS) modules.set(`./messages/${area}.en`, await import(`../src/lib/i18n/messages/${area}.en.ts`));
    const source = (await import(path)) as Record<string, Record<string, string>>;

    const code = groupCatalogue(readFileSync(path, "utf8"));
    const loaded = load(code, (request) => modules.get(request))[name] as Record<string, string>;
    // The order is what the French positions are read against.
    expect(Object.entries(loaded)).toEqual(Object.entries(source[name]!));
    expect(code).toContain("...grouped([");
  });

  it("writes a shared prefix once, and keeps a lone or numbered key whole", () => {
    const code = groupCatalogue(
      'export const demo = {\n  "a.one": "1",\n  "a.two": "2",\n  ...more,\n  "b.only": "3",\n  "c.404": "4",\n};\n',
    );
    expect(code).toContain('["a.", {');
    expect(code).toContain('"b.only": "3"');
    expect(code).toContain('"c.404": "4"');
  });

  it("refuses an entry it cannot read", () => {
    expect(() => groupCatalogue('const other = "x";\nexport const demo = { other };\n')).toThrow(/cannot read/);
  });
});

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
    expect(Object.keys(load(code, english)[area] as object)).toEqual(Object.keys(english[area] as object));
    for (const key of Object.keys(french[area]!)) expect(code).not.toContain(`"${key}"`);
  });

  // A phone under `/a/` downloads the language it reads and no other (S112-12).
  it.each(["appsShell", "appsBlocks", "appsStart", "appsConversation", "appsPhone", "appsFields"])(
    "%s: the people of an app get a French module that needs no English one",
    async (area) => {
      const path = join(MESSAGES, `${area}.fr.ts`);
      const loader = catalogueLoader.bind({ resourcePath: path, addDependency: () => {} } as never);
      const code = loader(readFileSync(path, "utf8")) as string;
      const french = (await import(`../src/lib/i18n/messages/${area}.fr.ts`)) as Record<string, unknown>;

      expect(load(code, () => { throw new Error("imports at run time"); })[area]).toEqual(french[area]);
    },
  );

  it("fr.ts: the top catalogue's own messages are a list too, its areas spread as they were", async () => {
    const source = readFileSync(join(WEB, "src/lib/i18n/fr.ts"), "utf8");
    const englishSource = readFileSync(join(WEB, "src/lib/i18n/en.ts"), "utf8");
    const english = (await import("../src/lib/i18n/en.ts")) as Record<string, unknown>;
    const french = (await import("../src/lib/i18n/fr.ts")) as { fr: Record<string, string> };
    const modules = new Map<string, unknown>([["./en", english]]);
    for (const area of AREAS) modules.set(`./messages/${area}.fr`, await import(`../src/lib/i18n/messages/${area}.fr.ts`));

    const code = indexCatalogue(source, englishSource);
    expect(load(code, (request) => modules.get(request)).fr).toEqual(french.fr);
    expect(code).not.toContain('"common.close"');
  });

  it("leaves a message written as in English out of the list, and reads it from the English module", () => {
    const english = 'export const demo = {\n  "demo.one": "Same",\n  "demo.two": "Two",\n  "demo.three": "Same too",\n};\n';
    const french =
      'import type { demo as english } from "./demo.en";\n\n' +
      'export const demo: Record<keyof typeof english, string> = {\n  "demo.one": "Same",\n  "demo.two": "Deux",\n  "demo.three": "Same too",\n};\n'; // lang: fr-ok
    const code = indexCatalogue(french, english);
    expect(code).not.toContain("Same");
    const demo = { "demo.one": "Same", "demo.two": "Two", "demo.three": "Same too" };
    expect(load(code, { demo }).demo).toEqual({ "demo.one": "Same", "demo.two": "Deux", "demo.three": "Same too" }); // lang: fr-ok
  });

  it("refuses a French key the English module lacks", () => {
    const english = 'export const demo = {\n  "demo.one": "One",\n} as const;\n';
    const french =
      'import type { demo as english } from "./demo.en";\n\n' +
      'export const demo: Record<keyof typeof english, string> = {\n  "demo.two": "Deux", // lang: fr-ok\n};\n';
    expect(() => indexCatalogue(french, english)).toThrow(/demo\.one/);
  });

  it("refuses a module that is not a French message module", () => {
    expect(() => indexCatalogue("export const x = 1;\n", "")).toThrow(/import type/);
  });

  it("the build runs the loader on the message modules, and on no other", async () => {
    vi.resetModules();
    const config = (await import("../next.config.mjs")).default as {
      turbopack?: { rules?: Record<string, { loaders?: string[]; condition?: { path?: RegExp } }> };
    };
    const rule = config.turbopack?.rules?.["*.ts"];
    expect(rule?.loaders).toEqual(["./scripts/catalogue-loader.mjs"]);
    for (const path of [join(MESSAGES, "agents.fr.ts"), join(MESSAGES, "agents.en.ts"), join(WEB, "src/lib/i18n/en.ts"), join(WEB, "src/lib/i18n/fr.ts")]) {
      expect(rule?.condition?.path?.test(path)).toBe(true);
    }
    for (const path of [join(WEB, "src/lib/i18n/core.ts"), join(WEB, "src/lib/i18n/same-in-french.ts")]) {
      expect(rule?.condition?.path?.test(path)).toBe(false);
    }
  });
});

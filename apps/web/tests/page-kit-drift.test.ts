// @vitest-environment node
/**
 * The page kit (S97-03, ADR 0309 §4) is made of the console's own dependencies by `pnpm page:kit` and committed beside
 * the API's page libraries. These are COPIES and a BUILD: if someone bumps React, `htm`, esbuild or a design-system
 * package and forgets to run it, the API would dress pages with what the console no longer ships. And a kit version
 * once served is never rewritten: other bytes need a higher KIT_VERSION.
 */
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";
import { KIT, KIT_VERSION, LIBS, manifestText, merged, plannedKit, readManifest } from "../scripts/page-kit.mts";

it("every file of the kit is what the installed packages make (run `pnpm page:kit`; the kit's bytes need a new KIT_VERSION)", async () => {
  const planned = await plannedKit();
  const stale = [...planned.files].filter(([file, bytes]) => !existsSync(join(LIBS, file)) || !readFileSync(join(LIBS, file)).equals(bytes));
  expect(stale.map(([file]) => file)).toEqual([]);
}, 60_000);

it("the manifest lists them with their digest, the current kit first among the kits", async () => {
  const planned = await plannedKit();
  const manifest = readManifest();
  expect(manifestText(merged(manifest, planned).manifest)).toBe(readFileSync(join(LIBS, "manifest.json"), "utf-8"));
  expect(manifest.libraries.find((entry) => entry.name === KIT)?.file).toBe(`${KIT}-${KIT_VERSION}.js`);
}, 60_000);

it("a former kit stays listed when a new one is added, and a font's former version goes", () => {
  const entry = (name: string, version: string, file: string) => ({ name, version, file, sha256: "0", licence: "MIT" });
  const current = {
    libraries: [entry("chart.js", "4", "chart-4.js"), entry(KIT, "1.0.0", "kit-1.0.0.js"), entry("geist", "1", "geist-1.woff2")],
    stylesheets: [],
  };
  const planned = { files: new Map(), libraries: [entry(KIT, "1.1.0", "kit-1.1.0.js"), entry("geist", "2", "geist-2.woff2")], stylesheets: [] };
  const { manifest, removed } = merged(current, planned);
  expect(manifest.libraries.map((library) => library.file)).toEqual(["chart-4.js", "kit-1.1.0.js", "kit-1.0.0.js", "geist-2.woff2"]);
  expect(removed).toEqual(["geist-1.woff2", "geist-1.LICENSE.txt"]);
});

it("the kit is one script that sets `Kit` and calls neither eval nor Function", () => {
  const kits = readdirSync(LIBS).filter((file) => /^kit-.*\.js$/.test(file));
  expect(kits).toContain(`${KIT}-${KIT_VERSION}.js`);
  for (const file of kits) {
    const text = readFileSync(join(LIBS, file), "utf-8");
    expect(text).toContain("globalThis.Kit=Object.freeze(");
    expect(text).not.toMatch(/\beval\(|\bFunction\(|importScripts/);
  }
});

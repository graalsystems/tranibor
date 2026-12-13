// @vitest-environment node
/**
 * The API judges a served theme with the graal design system's data (schemas, budget, roles, defaults,
 * derivations, shipped themes, conformance cases), and the desktop app wears its stylesheet. Those are
 * COPIES, made by `pnpm theme:defaults`; if someone bumps `@graalsystems/theme` or `@graalsystems/outputs` and forgets to
 * run it, the API would judge a theme against colours the console no longer has.
 */
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { expect, it } from "vitest";
import { CONFORMANCE_DIR, DESKTOP_CSS, RUNTIME_DIR, RUNTIME_FILES, plannedFiles } from "../scripts/export-theme-defaults.mts";

it("every copied file is what the installed design-system packages ship (run `pnpm theme:defaults`)", () => {
  const stale: string[] = [];
  for (const [path, bytes] of plannedFiles()) {
    if (!existsSync(path) || !readFileSync(path).equals(bytes)) stale.push(path);
  }
  expect(stale).toEqual([]);
});

it("no case was removed upstream and left behind (a stale conformance case would test a retired rule)", () => {
  const planned = new Set([...plannedFiles().keys()]);
  const onDisk = readdirSync(join(CONFORMANCE_DIR, "cases")).map((f) => join(CONFORMANCE_DIR, "cases", f));
  expect(onDisk.filter((path) => !planned.has(path))).toEqual([]);
  expect(readdirSync(RUNTIME_DIR).filter((f) => f.endsWith(".json") && !(RUNTIME_FILES as readonly string[]).includes(f))).toEqual([]);
});

it("the roles of the defaults are the 101 overridable ones, as #rrggbb in both modes", () => {
  const defaults = JSON.parse(readFileSync(join(RUNTIME_DIR, "defaults.json"), "utf-8"));
  for (const mode of ["dark", "light"]) {
    const roles = Object.keys(defaults[mode]);
    expect(roles).toHaveLength(101);
    for (const role of roles) expect(defaults[mode][role], role).toMatch(/^#[0-9a-f]{6}$/);
  }
});

it("the desktop stylesheet is the generated copy, with the stylesheet's own marker", () => {
  expect(readFileSync(DESKTOP_CSS, "utf-8")).toContain("@graalsystems/outputs standalone.css: generated, do not edit");
  expect(dirname(DESKTOP_CSS)).toMatch(/apps\/desktop\/ui$/);
});

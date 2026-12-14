/**
 * Copies what the Python side of the theme needs out of the graal design system (ADR 0299; before it:
 * S39-03, ADR 0064, which generated the defaults from `theme.css`).
 *
 * - `@graalsystems/theme`'s `dist/data/` (what `graal-theme data` writes): the two JSON Schemas, `budget.json`,
 *   `roles.json`, `defaults.json`, `derivations.json` and `shipped-themes.json` go to
 *   `apps/api/src/tranibor_api/theme_data/` (read by `tranibor_api.theme`); the conformance suite (cases,
 *   verdicts, hashes) goes to `apps/api/tests/theme_conformance/` (read by `test_theme_conformance.py`).
 * - `@graalsystems/outputs`' `standalone-auto.css` goes to `apps/desktop/ui/graal.css`, the desktop app's stylesheet.
 *
 * Nothing is typed by hand: bump the packages, run `pnpm theme:defaults`, commit. The drift test
 * (`tests/theme-defaults-drift.test.ts`) fails when the committed copies differ from the installed packages.
 */
import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";

const REPO = resolve(import.meta.dirname, "../../..");
export const RUNTIME_DIR = join(REPO, "apps/api/src/tranibor_api/theme_data");
export const CONFORMANCE_DIR = join(REPO, "apps/api/tests/theme_conformance");
export const DESKTOP_CSS = join(REPO, "apps/desktop/ui/graal.css");

/** The files `tranibor_api.theme` reads at run time. */
export const RUNTIME_FILES = [
  "theme.schema.json",
  "theme.resolved.schema.json",
  "budget.json",
  "roles.json",
  "defaults.json",
  "derivations.json",
  "shipped-themes.json",
] as const;
/** The conformance files kept (`themes.json`, the debugging dump, is not). */
const CONFORMANCE_TOP = ["verdicts.json", "hashes.json"] as const;

const require = createRequire(import.meta.url);

/** Absolute path of a file of an installed package (its `exports` must expose `package.json`). */
function packageDir(name: string): string {
  return dirname(require.resolve(`${name}/package.json`));
}

/** Every file to write, by absolute path, as the installed packages say. */
export function plannedFiles(): Map<string, Buffer> {
  const planned = new Map<string, Buffer>();
  const data = join(packageDir("@graalsystems/theme"), "dist/data");
  for (const file of RUNTIME_FILES) planned.set(join(RUNTIME_DIR, file), readFileSync(join(data, file)));
  for (const file of CONFORMANCE_TOP)
    planned.set(join(CONFORMANCE_DIR, file), readFileSync(join(data, "conformance", file)));
  const cases = join(data, "conformance/cases");
  for (const file of readdirSync(cases).sort())
    planned.set(join(CONFORMANCE_DIR, "cases", file), readFileSync(join(cases, file)));
  planned.set(DESKTOP_CSS, readFileSync(join(packageDir("@graalsystems/outputs"), "dist/standalone-auto.css")));
  return planned;
}

if (process.argv[1] && resolve(process.argv[1]) === import.meta.filename) {
  const planned = plannedFiles();
  rmSync(join(CONFORMANCE_DIR, "cases"), { recursive: true, force: true });
  for (const [path, bytes] of planned) {
    mkdirSync(dirname(path), { recursive: true });
    writeFileSync(path, bytes);
  }
  console.log(`wrote ${planned.size} files (theme_data, theme_conformance, desktop graal.css)`);
}

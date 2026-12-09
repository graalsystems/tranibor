// SPDX-License-Identifier: Apache-2.0
/**
 * The French message modules ship without their keys (bundle budget, #2717; ADR 0274).
 *
 * `lib/i18n/messages/<area>.fr.ts` repeats every key of `<area>.en.ts` (about 7,000 keys, 200 kB of the
 * French chunk). The English module ships with every page anyway, and its keys are in source order, so the
 * French module can name each message by the position of its key there: this loader, run by the bundler
 * only (`next.config.mjs`, `turbopack.rules`), writes `12: "…"` where the source says `"agents.x": "…"`,
 * and rebuilds the keyed record from `Object.keys(english)` when the module loads. The source, the types,
 * the tests and the catalogue checks still read the keyed module.
 *
 * It refuses a module it does not recognise rather than ship a wrong catalogue: a French key the English
 * module lacks, a French module without its `export const <area>: Record<keyof typeof english, string>`.
 */
import { readFileSync } from "node:fs";

const KEY = /^(\s*)"([^"\\]+)":/gm;
const IMPORT = /^import type \{ (\w+) as english \} from "(\.\/[\w.]+\.en)";$/m;

/** The French module's source, its keys turned into the positions of the English keys. */
export function indexCatalogue(source, englishSource, path = "a French message module") {
  const order = new Map();
  for (const match of englishSource.matchAll(KEY)) {
    if (!order.has(match[2])) order.set(match[2], order.size);
  }
  const imported = IMPORT.exec(source);
  if (!imported) throw new Error(`${path}: no \`import type { <area> as english }\` line`);
  const area = imported[1];
  const head = `export const ${area}: Record<keyof typeof english, string> = {`;
  if (!source.includes(head)) throw new Error(`${path}: no \`${head}\``);
  const indexed = source
    .replace(imported[0], `import { ${area} as english } from "${imported[2]}";`)
    .replace(head, "const indexed: Record<number, string> = {")
    .replace(KEY, (_, indent, key) => {
      const index = order.get(key);
      if (index === undefined) throw new Error(`${path}: the key "${key}" is not in the English module`);
      return `${indent}${index}:`;
    });
  return (
    `${indexed}\n` +
    `export const ${area} = Object.fromEntries(Object.keys(english).map((key, index) => [key, indexed[index]])) as Record<keyof typeof english, string>;\n`
  );
}

/** The webpack loader Turbopack runs on `lib/i18n/messages/*.fr.ts`. */
export default function catalogueLoader(source) {
  const englishPath = this.resourcePath.replace(/\.fr\.ts$/, ".en.ts");
  this.addDependency(englishPath);
  return indexCatalogue(source, readFileSync(englishPath, "utf8"), this.resourcePath);
}


// SPDX-License-Identifier: Apache-2.0
/**
 * The message modules ship shorter than they are written (bundle budget, #2717; ADR 0274).
 *
 * English: the keys of one area repeat their prefix from line to line; neighbours share it, and the module
 * puts the whole keys back together when it loads.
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
import ts from "typescript";

const FRENCH_KEY = /^(\s*)"([^"\\]+)":/gm;
const IMPORT = /^import type \{ (\w+) as english \} from "(\.\/[\w.]+\.en)";$/m;

/** The French module's source, its keys turned into the positions of the English keys. */
export function indexCatalogue(source, englishSource, path = "a French message module") {
  const order = new Map();
  for (const match of englishSource.matchAll(FRENCH_KEY)) {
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
    .replace(FRENCH_KEY, (_, indent, key) => {
      const index = order.get(key);
      if (index === undefined) throw new Error(`${path}: the key "${key}" is not in the English module`);
      return `${indent}${index}:`;
    });
  return (
    `${indexed}\n` +
    `export const ${area} = Object.fromEntries(Object.keys(english).map((key, index) => [key, indexed[index]])) as Record<keyof typeof english, string>;\n`
  );
}

/**
 * The object literal a catalogue module declares: its parts in source order, each a `...spread` or a run of
 * `"key": value` entries, and all its entries.
 */
function catalogue(source, path) {
  const file = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true);
  for (const statement of file.statements) {
    if (!ts.isVariableStatement(statement)) continue;
    let node = statement.declarationList.declarations[0]?.initializer;
    while (node && (ts.isAsExpression(node) || ts.isSatisfiesExpression(node))) node = node.expression;
    if (!node || !ts.isObjectLiteralExpression(node)) continue;
    const parts = [];
    const entries = [];
    const spreads = [];
    for (const property of node.properties) {
      if (ts.isSpreadAssignment(property) && ts.isIdentifier(property.expression)) {
        spreads.push(property.expression.text);
        parts.push({ spread: property.expression.text });
      } else if (ts.isPropertyAssignment(property) && ts.isStringLiteral(property.name)) {
        const entry = { key: property.name.text, value: property.initializer };
        entries.push(entry);
        if (!parts.at(-1)?.entries) parts.push({ entries: [] });
        parts.at(-1).entries.push(entry);
      } else throw new Error(`${path}: cannot read the entry \`${property.getText(file).slice(0, 60)}\``);
    }
    return { file, start: node.getStart(file), end: node.end, parts, entries, spreads };
  }
  throw new Error(`${path}: no message object`);
}

/** The source with its message object replaced by `members`. */
function replaced(source, { start, end }, members) {
  return `${source.slice(0, start)}{${members.join(", ")}}${source.slice(end)}`;
}

/** A key is `<prefix><name>`: the prefix up to its last dot, which its neighbours share. */
const KEY = /^(.*\.)([^.]+)$/;

/** A run of entries written as `[prefix, { name: message }]` pairs, in their order. */
function groups(entries, file) {
  const runs = [];
  for (const { key, value } of entries) {
    const [, prefix, name] = KEY.exec(key) ?? [null, "", key];
    // An integer name would be read before its neighbours by `Object.keys`: it keeps its whole key.
    const [head, tail] = /^\d+$/.test(name) ? ["", key] : [prefix, name];
    const last = runs.at(-1);
    if (last?.prefix === head) last.names.push([tail, value]);
    else runs.push({ prefix: head, names: [[tail, value]] });
  }
  // A prefix alone on its run costs more bytes than it saves.
  const merged = [];
  for (const run of runs) {
    const group = run.names.length > 1 ? run : { prefix: "", names: [[run.prefix + run.names[0][0], run.names[0][1]]] };
    const last = merged.at(-1);
    if (last?.prefix === "" && group.prefix === "") last.names.push(...group.names);
    else merged.push(group);
  }
  return merged
    .map(({ prefix, names }) => {
      const lines = names.map(([name, value]) => `${JSON.stringify(name)}: ${value.getText(file)}`);
      return `[${JSON.stringify(prefix)}, {\n${lines.join(",\n")}\n}]`;
    })
    .join(",\n");
}

/**
 * The English module's source, neighbouring keys of one prefix written under it: `["agents.form.", {title:
 * "…"}]` for `"agents.form.title": "…"`, in the source order, which the French positions rely on.
 */
export function groupCatalogue(source, path = "an English message module") {
  const english = catalogue(source, path);
  const members = english.parts.map((part) =>
    part.spread ? `...${part.spread}` : `...grouped([\n${groups(part.entries, english.file)}\n])`,
  );
  const code = replaced(source, english, members);
  return `${code}\nfunction grouped(groups) {\n  const messages = {};\n  for (const [prefix, names] of groups) for (const name in names) messages[prefix + name] = names[name];\n  return messages;\n}\n`;
}

/** The webpack loader Turbopack runs on the message modules. */
export default function catalogueLoader(source) {
  if (this.resourcePath.endsWith("en.ts")) return groupCatalogue(source, this.resourcePath);
  const englishPath = this.resourcePath.replace(/\.fr\.ts$/, ".en.ts");
  this.addDependency(englishPath);
  return indexCatalogue(source, readFileSync(englishPath, "utf8"), this.resourcePath);
}

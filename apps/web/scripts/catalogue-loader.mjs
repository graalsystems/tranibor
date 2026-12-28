// SPDX-License-Identifier: Apache-2.0
/**
 * The message modules ship shorter than they are written (bundle budget, #2717; ADR 0274).
 *
 * English: the keys of one area repeat their prefix from line to line; neighbours share it, and the module
 * puts the whole keys back together when it loads.
 *
 * French: `lib/i18n/fr.ts` and `messages/<area>.fr.ts` repeat every key of their English module. The
 * English module ships with every page anyway, and its keys are in source order, so a French module can be
 * the list of its messages in that order: `["…", "…"]` where the source says `"agents.x": "…"`, the keyed
 * record rebuilt from `Object.keys(english)` when the module loads. A message written the same in both
 * languages is left out of the list and read from the English module.
 *
 * This loader is run by the bundler only (`next.config.mjs`, `turbopack.rules`): the source, the types, the
 * tests and the catalogue checks still read the keyed module. It refuses a module it does not recognise
 * rather than ship a wrong catalogue: a French key the English module lacks or the reverse, an entry that
 * is neither `"key": value` nor a `...spread`.
 */
import { readFileSync } from "node:fs";
import ts from "typescript";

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

const IMPORT = /^import type \{ (?:(\w+) as english|Messages) \} from "(\.\/(?:[\w.]+\.)?en)";$/m;

/** The French module's source, its entries turned into the list of its messages in the English order. */
export function indexCatalogue(source, englishSource, path = "a French message module") {
  const imported = IMPORT.exec(source);
  if (!imported) throw new Error(`${path}: no \`import type\` line naming its English module`);
  const french = catalogue(source, path);
  const english = catalogue(englishSource, `${path} (English)`);
  const values = new Map(french.entries.map((entry) => [entry.key, entry.value]));
  const list = english.entries.map(({ key, value: original }) => {
    const value = values.get(key);
    if (!value) throw new Error(`${path}: the key "${key}" has no French message`);
    values.delete(key);
    // A message written like its English one is a hole in the list, read from `english`.
    const same = ts.isStringLiteralLike(value) && ts.isStringLiteralLike(original) && value.text === original.text;
    return same ? "" : value.getText(french.file);
  });
  const [extra] = values.keys();
  if (extra !== undefined) throw new Error(`${path}: the key "${extra}" is not in the English module`);
  // `lib/i18n/fr.ts` imports the type `Messages`; the value it needs is `en`.
  const name = imported[1] ?? "en";
  const spreads = french.spreads.map((name) => `...${name}`);
  const code = replaced(source, french, ["...named([\n" + list.join(",\n") + ",\n])", ...spreads]).replace(
    imported[0],
    `import { ${name} as english } from "${imported[2]}";${imported[1] ? "" : `\n${imported[0]}`}`,
  );
  // The module's own keys are the English ones that none of its spreads bring, in the English order.
  return `${code}\nfunction named(values) {\n  const spreads = [${french.spreads.join(", ")}];\n  const keys = Object.keys(english).filter((key) => !spreads.some((spread) => key in spread));\n  if (keys.length !== values.length) throw new Error("a message catalogue does not match its English one");\n  return Object.fromEntries(keys.map((key, index) => [key, values[index] ?? english[key]]));\n}\n`;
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

/**
 * The French messages of the people of an app keep their keys, their prefixes shared as the English ones: a
 * list would be read against the English module, and a phone downloads the language it reads and no other
 * (S112-12).
 */
const OWN_KEYS = /messages[\\/]apps(Shell|Blocks|Start|Conversation|Phone|Fields)\.fr\.ts$/;

/** The webpack loader Turbopack runs on the message modules. */
export default function catalogueLoader(source) {
  if (this.resourcePath.endsWith("en.ts") || OWN_KEYS.test(this.resourcePath)) return groupCatalogue(source, this.resourcePath);
  const englishPath = this.resourcePath.replace(/fr\.ts$/, "en.ts");
  this.addDependency(englishPath);
  return indexCatalogue(source, readFileSync(englishPath, "utf8"), this.resourcePath);
}

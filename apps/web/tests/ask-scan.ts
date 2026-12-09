// SPDX-License-Identifier: Apache-2.0
/**
 * The scan behind `ask-i18n.test.ts` (S63-47, S63-113): what a person could read in the source of an Ask
 * screen without it going through the catalogue. One function, used by the test over the real screens and by
 * the test that feeds it a violating snippet, so the two cannot drift into two copies of the regexes.
 */

/** Source with comments and imports removed, so that only what a person could read is left. */
export function strip(text: string): string {
  return (
    text
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/^\s*\/\/.*$/gm, "")
      .replace(/^import .*$/gm, "")
      // Type arguments (`Promise<unknown>`) are not text.
      .replace(/\b[A-Z]\w*<[^<>()]*>/g, "T")
  );
}

/** Plain words touching a JSX expression (`Hello {name}`, `{count} items`): punctuation of code is not text. */
const KEYWORDS = new Set(["catch", "finally", "return", "else", "try", "default", "void", "async"]);
export function textNextToExpressions(source: string): string[] {
  const out: string[] = [];
  const words = String.raw`([A-Za-z][A-Za-z ,.'!?…-]*[A-Za-z.!?…:])`;
  for (const m of source.matchAll(new RegExp(String.raw`[>}]\s*${words}\s*\{`, "g"))) out.push(m[1]!);
  for (const m of source.matchAll(new RegExp(String.raw`\}\s*${words}\s*<`, "g"))) out.push(m[1]!);
  return out.filter((w) => !KEYWORDS.has(w.trim()) && w.trim().length > 1 && !/^(export|interface|function|const|let|type|import)\b/.test(w.trim()));
}

/** Props that carry code, not words: a literal in any other string prop that reads as words is a finding. */
const TECHNICAL = new Set([
  "aria-keyshortcuts", "className", "href", "type", "key", "id", "role", "name", "htmlFor", "target", "rel", "tone", "size", "variant",
  "value", "data-testid", "autoComplete", "inputMode", "method", "action", "src", "width", "height", "viewBox",
  "d", "fill", "stroke", "strokeWidth", "side", "align", "padding", "as", "kind", "mode", "lang", "dir", "icon",
  "accept", "pattern", "step", "min", "max", "rows", "cols", "style", "color", "level", "density",
]);
const reads = (v: string) => /[A-Za-z]{2,}/.test(v) && (/\s/.test(v.trim()) || /^[A-Z]/.test(v));

/**
 * What a person could read in `text` (a file's content) that does not go through the catalogue: JSX text
 * between tags or next to an expression, a literal string prop that is not a technical one, a literal message
 * given to `setError`. `name` only labels the findings.
 */
export function hardCodedStrings(name: string, text: string): string[] {
  const found: string[] = [];
  // A key given to `t(...)` is the catalogue's business, checked elsewhere.
  const source = strip(text).replace(/\bt\(\s*"[^"]+"/g, "t(KEY");
  if (name.endsWith(".tsx")) {
    // Text between two tags, across lines; and text touching an expression (`Hello {name}`, `{count} items`).
    for (const m of source.matchAll(/>\s*([A-Za-z][^<>{}=;]*[A-Za-z.!?…])\s*</g)) found.push(`${name}: text "${m[1]}"`);
    for (const w of textNextToExpressions(source)) found.push(`${name}: text next to an expression "${w}"`);
  }
  // A literal string prop whatever its name, minus the technical ones (this replaces a fixed list of four).
  for (const m of source.matchAll(/\s([A-Za-z][\w-]*)="([^"{}]+)"/g)) {
    const [, prop, value] = m;
    if (!TECHNICAL.has(prop!) && !prop!.startsWith("data-") && reads(value!)) found.push(`${name}: prop ${prop}="${value}"`);
  }
  for (const m of source.matchAll(/\bsetError\([^;\n]*[(:?]\s*"([A-Za-z][A-Za-z ,.'-]{5,})"/g)) found.push(`${name}: message "${m[1]}"`);
  return found;
}

// SPDX-License-Identifier: Apache-2.0
/**
 * A JSON value written as YAML, for a person to read and copy (S90-23, the agent's Contents tab). The
 * console has a YAML grammar for its editor and no YAML writer, and a version's spec is plain JSON: this
 * writes block style, keys in their order, a multi-line string as a literal block (so instructions read
 * as written), and quotes every string a YAML reader could take for something else (`true`, `1.0`,
 * `2026-12-20`, `a: b`, a leading `-`). Whatever it cannot write plainly it writes as a JSON string,
 * which is valid YAML: the text always reads back to the same value.
 */

const RESERVED = /^(?:true|false|yes|no|on|off|y|n|null|~)$/i;
/** A plain scalar: starts with a letter, `_` or `/`, then only characters no YAML reader treats specially. */
const PLAIN = /^[A-Za-z_/][\w ./@+-]*(?::[\w./@+-][\w ./@+-]*)*$/;
/** What a literal block may hold: printable text and tabs, nothing a reader would normalise. */
const BLOCK_SAFE = /^[^\u0000-\u0008\u000b-\u001f\u007f-\u009f\u2028\u2029\ufeff]*$/;

function pad(indent: number): string {
  return " ".repeat(indent);
}

function plain(text: string): boolean {
  return (
    PLAIN.test(text) &&
    !RESERVED.test(text) &&
    !text.endsWith(" ") &&
    !text.includes(" #")
  );
}

function quoted(text: string): string {
  return plain(text) ? text : JSON.stringify(text);
}

/**
 * A literal block for a multi-line string: the header (`|` when it ends with one newline, `|-` with
 * none) and its lines; `null` when the string is better quoted (a first line that starts with a space,
 * which the reader would take for indentation, several trailing newlines, a control character).
 */
function literalBlock(text: string): { header: string; lines: string[] } | null {
  if (!text.includes("\n") || !BLOCK_SAFE.test(text)) return null;
  if (text.includes("\r") || text.endsWith("\n\n")) return null;
  const firstWritten = text.split("\n").find((line) => line.trim() !== "");
  if (firstWritten === undefined || /^[ \t]/.test(firstWritten)) return null;
  const keep = text.endsWith("\n");
  const body = keep ? text.slice(0, -1) : text;
  return { header: keep ? "|" : "|-", lines: body.split("\n") };
}

function inline(value: unknown): string {
  if (value === null || value === undefined) return "null";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "number")
    return Number.isFinite(value) ? String(value) : JSON.stringify(String(value));
  if (typeof value === "string") return quoted(value);
  if (Array.isArray(value)) return "[]";
  return "{}";
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function entries(value: Record<string, unknown>): Array<[string, unknown]> {
  return Object.entries(value).filter(([, v]) => v !== undefined);
}

function nested(value: unknown): boolean {
  return (
    (Array.isArray(value) && value.length > 0) ||
    (isRecord(value) && entries(value).length > 0)
  );
}

function block(value: unknown, indent: number): string[] {
  if (Array.isArray(value)) return value.flatMap((item) => listItem(item, indent));
  if (isRecord(value))
    return entries(value).flatMap(([key, v]) => entry(key, v, indent));
  return [`${pad(indent)}${inline(value)}`];
}

function entry(key: string, value: unknown, indent: number): string[] {
  const name = `${pad(indent)}${quoted(key)}:`;
  if (nested(value)) return [name, ...block(value, indent + 2)];
  if (typeof value === "string") {
    const literal = literalBlock(value);
    if (literal)
      return [
        `${name} ${literal.header}`,
        ...literal.lines.map((line) => (line === "" ? "" : `${pad(indent + 2)}${line}`)),
      ];
  }
  return [`${name} ${inline(value)}`];
}

function listItem(value: unknown, indent: number): string[] {
  const dash = `${pad(indent)}- `;
  if (nested(value)) {
    const [first, ...rest] = block(value, indent + 2);
    return [`${dash}${first!.slice(indent + 2)}`, ...rest];
  }
  if (typeof value === "string") {
    const literal = literalBlock(value);
    if (literal)
      return [
        `${dash}${literal.header}`,
        ...literal.lines.map((line) => (line === "" ? "" : `${pad(indent + 2)}${line}`)),
      ];
  }
  return [`${dash}${inline(value)}`];
}

/** The value as a YAML document, ending with a newline. */
export function toYaml(value: unknown): string {
  return `${block(value, 0).join("\n")}\n`;
}

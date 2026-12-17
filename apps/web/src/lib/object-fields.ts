// SPDX-License-Identifier: Apache-2.0
/** A JSON object as rows a person edits: a name, a kind of value, the value as typed. */
export const KINDS = ["text", "number", "boolean", "list", "json"] as const;
export type Kind = (typeof KINDS)[number];
export interface Row {
  id: number;
  name: string;
  kind: Kind;
  text: string;
}
export type Problem = "name" | "twice" | "number" | "json";

let next = 0;
export const emptyRow = (): Row => ({ id: ++next, name: "", kind: "text", text: "" });

/** A list is offered as lines only when its lines read back as that very list; anything else stays as it is written. */
const asLines = (value: unknown): string | null =>
  Array.isArray(value) && value.length > 0 && value.every((v) => typeof v === "string" && v.trim() === v && v && !/[\r\n]/.test(v))
    ? value.join("\n")
    : null;

export function rowsOf(value: Record<string, unknown>): Row[] {
  return Object.entries(value).map(([name, v]) => {
    const row = (kind: Kind, text: string): Row => ({ id: ++next, name, kind, text });
    if (typeof v === "string") return row("text", v);
    if (typeof v === "number") return row("number", String(v));
    if (typeof v === "boolean") return row("boolean", String(v));
    const lines = asLines(v);
    return lines === null ? row("json", JSON.stringify(v)) : row("list", lines);
  });
}

const linesOf = (text: string) => text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);

function valueOf(row: Row): { value: unknown } | { problem: Problem } {
  if (row.kind === "text") return { value: row.text };
  if (row.kind === "boolean") return { value: row.text === "true" };
  if (row.kind === "list") return { value: linesOf(row.text) };
  if (row.kind === "number") {
    const number = Number(row.text.trim());
    return row.text.trim() && Number.isFinite(number) ? { value: number } : { problem: "number" };
  }
  try {
    return { value: JSON.parse(row.text) as unknown };
  } catch {
    return { problem: "json" };
  }
}

/** The object the rows write, or what to correct, by row. A row with neither name nor value is not a row yet. */
export function objectOf(rows: Row[]): { value: Record<string, unknown> } | { problems: Record<number, Problem> } {
  const problems: Record<number, Problem> = {};
  const entries: [string, unknown][] = [];
  const names = new Set<string>();
  for (const row of rows) {
    const name = row.name.trim();
    if (!name && !row.text.trim()) continue;
    const read = valueOf(row);
    if (!name) problems[row.id] = "name";
    else if (names.has(name)) problems[row.id] = "twice";
    else if ("problem" in read) problems[row.id] = read.problem;
    else entries.push([name, read.value]);
    names.add(name);
  }
  return Object.keys(problems).length > 0 ? { problems } : { value: Object.fromEntries(entries) };
}

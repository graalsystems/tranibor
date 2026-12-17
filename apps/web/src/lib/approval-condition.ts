// SPDX-License-Identifier: Apache-2.0
/**
 * An approval condition (ADR 0250) as sentences a person writes: "amount is at least 1000". Stored, it stays a
 * JSON Schema; this module writes a few shapes of it and reads back those very shapes, nothing else.
 *
 * Every shape but `given` fails toward a person, as ADR 0250 §2 asks: a call that leaves the argument out matches.
 * `tests/web/test_approval_condition_shapes.py` plays them on the API's own evaluator, from
 * `tests/fixtures/approval-conditions.json`.
 */
export const TESTS = [
  "at_least", "above", "at_most", "below", "one_of", "not_one_of", "starts", "ends", "contains", "given",
] as const;
export type Test = (typeof TESTS)[number];
export interface Rule {
  argument: string;
  test: Test;
  /** One number for a comparison, the listed values for a list, one text for a part of a text, none for `given`. */
  values: string[];
}
export interface Condition {
  /** With several rules: a person is asked when any of them holds, or only when all do. */
  mode: "any" | "all";
  rules: Rule[];
}
export type Schema = Record<string, unknown>;

const BOUND = { at_least: "minimum", above: "exclusiveMinimum", at_most: "maximum", below: "exclusiveMaximum" } as const;
const TEXT = { starts: ["^", ""], ends: ["", "$"], contains: ["", ""] } as const;

export const isBound = (test: Test): test is keyof typeof BOUND => test in BOUND;
export const isList = (test: Test): boolean => test === "one_of" || test === "not_one_of";

const asNumber = (text: string): number | null => {
  const value = Number(text.trim());
  return text.trim() !== "" && Number.isFinite(value) ? value : null;
};

/** A listed value as a call may send it: `5` is also the text "5", `true` also the text "true". */
const spellings = (text: string): unknown[] => {
  const number = asNumber(text);
  if (number !== null && String(number) === text) return [text, number];
  return text === "true" || text === "false" ? [text, text === "true"] : [text];
};

/** The listed values, as JSON Schema writes one value or several. */
const among = (values: string[]): Schema => {
  const all = values.flatMap(spellings);
  return all.length === 1 ? { const: all[0] } : { enum: all };
};

/** `{project}` keeps its braces: the platform replaces it by the project's name before the test (ADR 0250 §1). */
const literal = (text: string) =>
  text.split("{project}").map((part) => part.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&")).join("{project}");

function shapeOf({ argument, test, values }: Rule): Schema {
  const of = (schema: Schema) => ({ properties: { [argument]: schema } });
  if (isBound(test)) return of({ [BOUND[test]]: asNumber(values[0] ?? "") });
  if (test === "one_of") return of(among(values));
  // "Free only for these": the argument must be there, and be one of them.
  if (test === "not_one_of") return { not: { ...of(among(values)), required: [argument] } };
  if (test === "given") return { required: [argument] };
  const [before, after] = TEXT[test as keyof typeof TEXT];
  return of({ pattern: `${before}${literal(values[0] ?? "")}${after}` });
}

/** The condition as it is stored. */
export function schemaOf({ mode, rules }: Condition): Schema {
  const shapes = rules.map(shapeOf);
  return shapes.length === 1 ? shapes[0]! : { [mode === "any" ? "anyOf" : "allOf"]: shapes };
}

export type Problem = "argument" | "unknown" | "number" | "values" | "text";

/** What is missing in a rule, or wrong; `declared` are the operation's arguments, when the console knows them. */
export function problemOf(rule: Rule, declared?: string[]): Problem | null {
  if (!rule.argument.trim()) return "argument";
  if (declared?.length && !declared.includes(rule.argument)) return "unknown";
  if (rule.test === "given") return null;
  if (isBound(rule.test)) return asNumber(rule.values[0] ?? "") === null ? "number" : null;
  if (isList(rule.test)) return rule.values.length === 0 ? "values" : null;
  return rule.values[0] ? null : "text";
}

const isObject = (value: unknown): value is Schema =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** One shape read back, or null. A guess is enough here: `conditionOf` keeps it only if it writes the same schema. */
function ruleOf(schema: unknown): Rule | null {
  if (!isObject(schema)) return null;
  if (isObject(schema.not)) {
    const free = ruleOf({ properties: schema.not.properties });
    return free?.test === "one_of" ? { ...free, test: "not_one_of" } : null;
  }
  if (Array.isArray(schema.required) && schema.properties === undefined)
    return { argument: String(schema.required[0] ?? ""), test: "given", values: [] };
  if (!isObject(schema.properties)) return null;
  const [argument, tested] = Object.entries(schema.properties)[0] ?? [];
  if (argument === undefined || !isObject(tested)) return null;
  for (const [test, keyword] of Object.entries(BOUND))
    if (typeof tested[keyword] === "number")
      return { argument, test: test as Test, values: [String(tested[keyword])] };
  const listed = Array.isArray(tested.enum) ? tested.enum : "const" in tested ? [tested.const] : null;
  if (listed) return { argument, test: "one_of", values: [...new Set(listed.map(String))] };
  if (typeof tested.pattern !== "string") return null;
  const starts = tested.pattern.startsWith("^");
  const ends = !starts && /(^|[^\\])(\\\\)*\$$/.test(tested.pattern);
  const bare = tested.pattern.slice(starts ? 1 : 0, ends ? -1 : undefined);
  return {
    argument,
    test: starts ? "starts" : ends ? "ends" : "contains",
    values: [bare.replace(/\\([\\^$.*+?()[\]{}|])/g, "$1")],
  };
}

/** Two JSON documents that say the same, whatever the order of their keys. */
export function sameJson(a: unknown, b: unknown): boolean {
  if (Array.isArray(a) && Array.isArray(b))
    return a.length === b.length && a.every((item, i) => sameJson(item, b[i]));
  if (!isObject(a) || !isObject(b)) return a === b;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((key) => Object.hasOwn(b, key) && sameJson(a[key], b[key]));
}

/**
 * The stored schema as rules, or null when it says anything these rules do not write themselves, to the last
 * keyword: such a condition is shown and edited as it is stored, never put in words that could be wrong.
 */
export function conditionOf(schema: Schema | null | undefined): Condition | null {
  if (!schema) return null;
  const several = schema.anyOf ?? schema.allOf;
  const read = (Array.isArray(several) ? several : [schema]).map(ruleOf);
  if (read.length === 0 || read.some((rule) => rule === null || problemOf(rule) !== null)) return null;
  const condition: Condition = { mode: schema.allOf ? "all" : "any", rules: read as Rule[] };
  return sameJson(schemaOf(condition), schema) ? condition : null;
}

// SPDX-License-Identifier: Apache-2.0
/**
 * The limits of a granted read (S108-08), between the form and the JSON Schema that is sent (ADR 0128).
 *
 * The API judges a call with `properties` and `required` as JSON Schema 2020-12 says: a `properties` entry says
 * nothing of a call that leaves the argument out, and `minimum` says nothing of a string. So a limited argument is
 * always required, and a range always names its type. A schema the form cannot say exactly is read as `null`
 * ("not expressible") and is left as it was written: nothing here ever widens a rule.
 */

export type Scalar = string | number | boolean;
export type ArgumentKind =
  "string" | "number" | "integer" | "boolean" | "other";

/** One argument an operation declares, as its input schema types it. */
export interface DeclaredArgument {
  name: string;
  kind: ArgumentKind;
  /** The values its `enum` declares, or null when it declares none. */
  choices: Scalar[] | null;
  description: string | null;
}

/** The limit a rule puts on one argument. */
export type Limit =
  | { argument: string; values: Scalar[] }
  | {
      argument: string;
      type: "number" | "integer";
      min?: number;
      max?: number;
    };

/** What the person chose for one argument: numbers and values stay as typed until the schema is built. */
export type Choice =
  | { mode: "none" }
  | { mode: "values"; text: string }
  | { mode: "choices"; picked: Scalar[] }
  | { mode: "range"; min: string; max: string }
  | { mode: "is"; value: boolean };

export type Choices = Record<string, Choice>;

export type LimitProblem =
  "noValue" | "notNumber" | "notInteger" | "emptyRange";

export type Built =
  | { ok: true; schema: Record<string, unknown> | null }
  | { ok: false; argument: string; problem: LimitProblem };

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isScalar(value: unknown): value is Scalar {
  return (
    typeof value === "string" ||
    typeof value === "boolean" ||
    (typeof value === "number" && Number.isFinite(value))
  );
}

const KINDS = ["string", "number", "integer", "boolean"] as const;

/** The declared type of a property, a nullable one counting as its other type; "other" when the form has no field. */
function kindOf(property: Record<string, unknown>): ArgumentKind {
  const either = property.anyOf ?? property.oneOf;
  const types: unknown[] = Array.isArray(either)
    ? either.map((branch) => (isObject(branch) ? branch.type : undefined))
    : [property.type].flat();
  const named = types.filter((type) => type !== "null");
  if (named.length === 1 && named[0] === undefined) {
    const values: unknown[] = Array.isArray(property.enum) ? property.enum : [];
    if (values.length && values.every((v) => typeof v === "string"))
      return "string";
  }
  return named.length === 1
    ? (KINDS.find((kind) => kind === named[0]) ?? "other")
    : "other";
}

/** The arguments `names` (what the grant may name) with what the operation's input schema says of each. */
export function declaredArguments(
  names: string[],
  inputSchema: unknown,
): DeclaredArgument[] {
  const properties =
    isObject(inputSchema) && isObject(inputSchema.properties)
      ? inputSchema.properties
      : {};
  return names.map((name) => {
    const found = Object.hasOwn(properties, name) ? properties[name] : null;
    const property = isObject(found) ? found : {};
    const values = Array.isArray(property.enum)
      ? property.enum.filter(isScalar)
      : [];
    return {
      name,
      kind: kindOf(property),
      choices: values.length ? values : null,
      description:
        typeof property.description === "string" ? property.description : null,
    };
  });
}

type Refusal = { problem: LimitProblem };

function number(text: string, integer: boolean): number | Refusal {
  const typed = text.trim();
  if (!/^-?\d+(\.\d+)?([eE][+-]?\d+)?$/.test(typed))
    return { problem: typed ? "notNumber" : "noValue" };
  const value = Number(typed);
  if (integer)
    return /^-?\d+$/.test(typed) && Number.isSafeInteger(value)
      ? value
      : { problem: "notInteger" };
  return Number.isFinite(value) ? value : { problem: "notNumber" };
}

function valuesSchema(values: Scalar[]): Record<string, unknown> {
  return values.length === 1 ? { const: values[0] } : { enum: values };
}

/** The schema of one limited argument, or why the choice cannot be written yet. */
function propertyOf(
  choice: Exclude<Choice, { mode: "none" }>,
  kind: ArgumentKind,
): Record<string, unknown> | Refusal {
  if (choice.mode === "is") return { const: choice.value };
  if (choice.mode === "choices")
    return choice.picked.length
      ? valuesSchema(choice.picked)
      : { problem: "noValue" };
  const integer = kind === "integer";
  if (choice.mode === "values") {
    const lines = choice.text
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);
    const values: Scalar[] = [];
    for (const line of lines) {
      const value = kind === "string" ? line : number(line, integer);
      if (typeof value === "object") return value;
      if (!values.includes(value)) values.push(value);
    }
    return values.length ? valuesSchema(values) : { problem: "noValue" };
  }
  const range: Record<string, unknown> = {
    type: integer ? "integer" : "number",
  };
  for (const [key, text] of [
    ["minimum", choice.min],
    ["maximum", choice.max],
  ] as const) {
    if (!text.trim()) continue;
    const bound = number(text, integer);
    if (typeof bound === "object") return bound;
    range[key] = bound;
  }
  const { minimum, maximum } = range as { minimum?: number; maximum?: number };
  if (minimum === undefined && maximum === undefined)
    return { problem: "noValue" };
  if (minimum !== undefined && maximum !== undefined && minimum > maximum)
    return { problem: "emptyRange" };
  return range;
}

/** The JSON Schema of the choices: null when nothing is limited. An unfinished choice is refused, never dropped. */
export function buildSchema(
  choices: Choices,
  declared: DeclaredArgument[],
): Built {
  const properties: [string, Record<string, unknown>][] = [];
  for (const { name, kind } of declared) {
    const choice = Object.hasOwn(choices, name) ? choices[name] : undefined;
    if (!choice || choice.mode === "none") continue;
    const property = propertyOf(choice, kind);
    if ("problem" in property)
      return {
        ok: false,
        argument: name,
        problem: property.problem as LimitProblem,
      };
    properties.push([name, property]);
  }
  return {
    ok: true,
    schema: properties.length
      ? {
          properties: Object.fromEntries(properties),
          required: properties.map(([name]) => name),
        }
      : null,
  };
}

function limitOf(argument: string, property: unknown): Limit | null {
  if (!isObject(property)) return null;
  const { type, ...rest } = property;
  const keys = Object.keys(rest);
  if (keys.length === 1 && (keys[0] === "const" || keys[0] === "enum")) {
    const values: unknown =
      keys[0] === "const" ? [rest.const] : (rest.enum as unknown);
    if (!Array.isArray(values) || !values.length || !values.every(isScalar))
      return null;
    const of = typeof values[0];
    if (!values.every((v) => typeof v === of)) return null;
    const typed =
      type === undefined ||
      (of === "number"
        ? type === "number" ||
          (type === "integer" && values.every((v) => Number.isInteger(v)))
        : type === of);
    return typed ? { argument, values } : null;
  }
  if (type !== "number" && type !== "integer") return null;
  if (!keys.length || keys.some((k) => k !== "minimum" && k !== "maximum"))
    return null;
  if (!keys.every((k) => Number.isFinite(rest[k]))) return null;
  const min = rest.minimum as number | undefined;
  const max = rest.maximum as number | undefined;
  if (min !== undefined && max !== undefined && min > max) return null;
  return {
    argument,
    type,
    ...(min === undefined ? {} : { min }),
    ...(max === undefined ? {} : { max }),
  };
}

/**
 * The limits a schema says, empty when it limits nothing, or null when it says anything else: another keyword, an
 * argument that is limited but may be left out, or one that must be given without being limited.
 */
export function readLimits(schema: unknown): Limit[] | null {
  if (schema === null || schema === undefined) return [];
  if (!isObject(schema)) return null;
  const { type, properties = {}, required = [], ...rest } = schema;
  if (Object.keys(rest).length || (type !== undefined && type !== "object"))
    return null;
  if (!isObject(properties) || !Array.isArray(required)) return null;
  const names = Object.keys(properties);
  if (
    required.length !== names.length ||
    !names.every((name) => required.includes(name))
  )
    return null;
  const limits = names.map((name) => limitOf(name, properties[name]));
  return limits.every((limit) => limit !== null) ? limits : null;
}

function choiceOf(limit: Limit, argument: DeclaredArgument): Choice | null {
  const { kind, choices } = argument;
  if ("type" in limit)
    return limit.type === kind
      ? {
          mode: "range",
          min: limit.min === undefined ? "" : String(limit.min),
          max: limit.max === undefined ? "" : String(limit.max),
        }
      : null;
  const { values } = limit;
  if (kind === "boolean")
    return values.length === 1 && typeof values[0] === "boolean"
      ? { mode: "is", value: values[0] }
      : null;
  if (kind === "other") return null;
  if (choices)
    return values.every((v) => choices.includes(v))
      ? { mode: "choices", picked: values }
      : null;
  // A typed field takes one value a line and trims it: a value it would alter is not expressible.
  const fits = values.every((v) =>
    kind === "string"
      ? typeof v === "string" && v !== "" && v === v.trim() && !v.includes("\n")
      : typeof v === "number" && (kind === "number" || Number.isSafeInteger(v)),
  );
  return fits ? { mode: "values", text: values.join("\n") } : null;
}

/** A schema read back into the form's fields, or null when the fields cannot say it exactly. */
export function readChoices(
  schema: unknown,
  declared: DeclaredArgument[],
): Choices | null {
  const limits = readLimits(schema);
  if (limits === null) return null;
  const entries: [string, Choice][] = [];
  for (const limit of limits) {
    const argument = declared.find((a) => a.name === limit.argument);
    const choice = argument ? choiceOf(limit, argument) : null;
    if (!choice) return null;
    entries.push([limit.argument, choice]);
  }
  return Object.fromEntries(entries);
}

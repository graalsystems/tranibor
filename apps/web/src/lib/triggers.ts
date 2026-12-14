// SPDX-License-Identifier: Apache-2.0
/**
 * What the triggers' form computes (S56-06, ADR 0113): the configuration's `triggers` and `start_rules` read
 * into what a person edits and written back, the checks the API would refuse anyway, and what an example of
 * the sender's message offers. No expression language here either: a place in the message is a JSON pointer.
 */
import type { MessageKey } from "@/lib/i18n";

/** A trigger as the project's configuration declares it (the contract's `TriggerConfig`). */
export interface TriggerConfig {
  name: string;
  title: string;
  body?: string;
  key?: string | null;
  labels?: string[];
  fields?: Record<string, string>;
  workflow?: string | null;
  when?: Record<string, string | string[]>;
  auth?: "token" | "signature";
  responsible?: string | null;
  connector?: string | null;
}

/** A start rule as the project's configuration declares it (the contract's `StartRule`). */
export interface StartRule {
  labels_any?: string[];
  labels_all?: string[];
  item_type?: string | null;
  states?: string[];
}

/** The two lists of a project's configuration; the generated type names neither yet. */
export const startsOf = (config: object | undefined) =>
  (config ?? {}) as { triggers?: TriggerConfig[]; start_rules?: StartRule[] };

export interface TriggerDraft {
  name: string;
  /** The chat connector that feeds it; empty: the other system calls its URL. */
  connector: string;
  workflow: string;
  title: string;
  body: string;
  key: string;
  labels: string[];
  fields: { name: string; pointer: string }[];
  when: { pointer: string; values: string[] }[];
  auth: "token" | "signature";
  responsible: string;
}

const NAME = /^[a-z0-9][a-z0-9-]{0,62}$/;
const POINTER = /^(\/([^~/]|~[01])*)+$/;
const PLACEHOLDER = /\{(\/[^{}]*)\}/g;
const EMAIL = /^[^@\s]+@[^@\s]+$/;
const MAX_TITLE = 500;
const MAX_BODY = 2000;
const MAX_LABELS = 20;

export function draftOf(trigger?: TriggerConfig): TriggerDraft {
  return {
    name: trigger?.name ?? "",
    connector: trigger?.connector ?? "",
    workflow: trigger?.workflow ?? "",
    title: trigger?.title ?? "",
    body: trigger?.body ?? "",
    key: trigger?.key ?? "",
    labels: trigger?.labels ?? [],
    fields: Object.entries(trigger?.fields ?? {}).map(([name, pointer]) => ({ name, pointer })),
    when: Object.entries(trigger?.when ?? {}).map(([pointer, values]) => ({
      pointer,
      values: Array.isArray(values) ? values : [values],
    })),
    auth: trigger?.auth ?? "token",
    responsible: trigger?.responsible ?? "",
  };
}

/** `issue/title` is `/issue/title`: the leading slash is the syntax's, not something to remember. */
function pointer(text: string): string {
  const typed = text.trim();
  return typed && !typed.startsWith("/") ? `/${typed}` : typed;
}

const filledFields = (draft: TriggerDraft) =>
  draft.fields
    .map((f) => ({ name: f.name.trim(), pointer: pointer(f.pointer) }))
    .filter((f) => f.name || f.pointer);
const filledWhen = (draft: TriggerDraft) =>
  draft.when
    .map((w) => ({ pointer: pointer(w.pointer), values: w.values }))
    .filter((w) => w.pointer || w.values.length > 0);

/**
 * The trigger to write. What the form does not know of the `original` is kept as it is; what is empty is left
 * out, so that the configuration holds only what was said.
 */
export function triggerOf(draft: TriggerDraft, original?: TriggerConfig): TriggerConfig {
  const fields = filledFields(draft);
  const when = filledWhen(draft);
  const written: Record<string, unknown> = {
    ...original,
    name: draft.name.trim(),
    title: draft.title.trim(),
    body: draft.body.trim() || undefined,
    key: pointer(draft.key) || undefined,
    labels: draft.labels.length ? draft.labels : undefined,
    fields: fields.length ? Object.fromEntries(fields.map((f) => [f.name, f.pointer])) : undefined,
    workflow: draft.workflow || undefined,
    when: when.length
      ? Object.fromEntries(when.map((w) => [w.pointer, w.values.length === 1 ? w.values[0] : w.values]))
      : undefined,
    // A chat connector's trigger has neither: the API refuses them together.
    auth: !draft.connector && draft.auth === "signature" ? "signature" : undefined,
    responsible: (!draft.connector && draft.responsible.trim()) || undefined,
    connector: draft.connector || undefined,
  };
  for (const [key, value] of Object.entries(written)) if (value === undefined) delete written[key];
  return written as unknown as TriggerConfig;
}

export type TriggerProblems = Partial<
  Record<"name" | "title" | "body" | "key" | "labels" | "fields" | "when" | "responsible", MessageKey>
>;

const badPlaceholder = (text: string) => [...text.matchAll(PLACEHOLDER)].some((m) => !POINTER.test(m[1]!));
const twice = (names: string[]) => new Set(names).size !== names.length;

/** What the API would refuse, said beside the field; `taken`: the names of the project's other triggers. */
export function problemsOf(draft: TriggerDraft, taken: string[]): TriggerProblems {
  const found: TriggerProblems = {};
  const name = draft.name.trim();
  if (!NAME.test(name)) found.name = "project.triggers.form.badName";
  else if (taken.includes(name)) found.name = "project.triggers.form.nameTaken";
  if (!draft.title.trim()) found.title = "project.triggers.form.needTitle";
  else if (draft.title.trim().length > MAX_TITLE) found.title = "project.triggers.form.tooLong";
  else if (badPlaceholder(draft.title)) found.title = "project.triggers.form.badPlaceholder";
  if (draft.body.trim().length > MAX_BODY) found.body = "project.triggers.form.tooLong";
  else if (badPlaceholder(draft.body)) found.body = "project.triggers.form.badPlaceholder";
  if (draft.key.trim() && !POINTER.test(pointer(draft.key))) found.key = "project.triggers.form.badPointer";
  if (draft.labels.length > MAX_LABELS) found.labels = "project.triggers.form.tooManyLabels";
  else if (draft.labels.some(badPlaceholder)) found.labels = "project.triggers.form.badPlaceholder";
  const fields = filledFields(draft);
  if (fields.some((f) => !f.name || !POINTER.test(f.pointer))) found.fields = "project.triggers.form.fieldIncomplete";
  else if (twice(fields.map((f) => f.name))) found.fields = "project.triggers.form.fieldTwice";
  const when = filledWhen(draft);
  if (when.some((w) => !POINTER.test(w.pointer) || w.values.length === 0))
    found.when = "project.triggers.form.whenIncomplete";
  else if (twice(when.map((w) => w.pointer))) found.when = "project.triggers.form.whenTwice";
  if (!draft.connector && draft.responsible.trim() && !EMAIL.test(draft.responsible.trim()))
    found.responsible = "project.triggers.form.badEmail";
  return found;
}

/** The fields the workflow requires and the trigger does not fill: each call would then be refused. */
export function missingFields(draft: TriggerDraft, required: string[]): string[] {
  const filled = new Set(filledFields(draft).map((f) => f.name));
  return required.filter((name) => !filled.has(name));
}

// ───────────────────────────── an example of the sender's message ─────────────────────────────

/** The example typed, when it is one: the API takes a JSON object and nothing else. */
export function parseExample(text: string): Record<string, unknown> | null {
  try {
    const value: unknown = JSON.parse(text);
    return value !== null && typeof value === "object" && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

/** A value as the API writes it in a text: nothing for an absent one, JSON for an object. */
export function asText(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value);
}

export function resolvePointer(at: string, payload: unknown): unknown {
  let node = payload;
  for (const raw of at.split("/").slice(1)) {
    const part = raw.replaceAll("~1", "/").replaceAll("~0", "~");
    if (node === null || typeof node !== "object" || !Object.hasOwn(node, part)) return undefined;
    node = (node as Record<string, unknown>)[part];
  }
  return node;
}

/** A text with each `{/place}` replaced by what the example holds there, as a call would render it. */
export function renderText(template: string, payload: unknown): string {
  return template.replace(PLACEHOLDER, (_, at: string) => asText(resolvePointer(at, payload)));
}

export interface ExampleValue {
  pointer: string;
  value: string;
}

const MAX_VALUES = 200;

/** Each value of the example with its place, in the order it is written; objects and lists are gone into. */
export function valuesOf(payload: unknown, at = "", found: ExampleValue[] = []): ExampleValue[] {
  if (found.length >= MAX_VALUES) return found;
  if (payload !== null && typeof payload === "object") {
    for (const [key, value] of Object.entries(payload))
      valuesOf(value, `${at}/${key.replaceAll("~", "~0").replaceAll("/", "~1")}`, found);
  } else if (at) found.push({ pointer: at, value: asText(payload) });
  return found;
}

/** Every place of the message a trigger reads, once each: what a try by hand asks a person to fill. */
export function placesRead(trigger: Pick<TriggerConfig, "title" | "body" | "key" | "labels" | "fields" | "when">): string[] {
  const inTexts = [trigger.title, trigger.body ?? "", ...(trigger.labels ?? [])].flatMap((text) =>
    [...text.matchAll(PLACEHOLDER)].map((m) => m[1]!),
  );
  return [
    ...new Set([
      ...(trigger.key ? [trigger.key] : []),
      ...inTexts,
      ...Object.values(trigger.fields ?? {}),
      ...Object.keys(trigger.when ?? {}),
    ]),
  ];
}

/** The message that holds each value at its place; a list's index is written as a key, which the API reads alike. */
export function messageOf(values: Record<string, unknown>): Record<string, unknown> {
  const message: Record<string, unknown> = {};
  for (const [at, value] of Object.entries(values)) {
    const parts = at.split("/").slice(1).map((raw) => raw.replaceAll("~1", "/").replaceAll("~0", "~"));
    let node = message;
    for (const part of parts.slice(0, -1)) {
      const inner = Object.hasOwn(node, part) ? node[part] : undefined;
      const next = inner !== null && typeof inner === "object" ? (inner as Record<string, unknown>) : {};
      Object.defineProperty(node, part, { value: next, enumerable: true, configurable: true, writable: true });
      node = next;
    }
    Object.defineProperty(node, parts.at(-1)!, { value, enumerable: true, configurable: true, writable: true });
  }
  return message;
}

// ───────────────────────────── start rules ─────────────────────────────

/** The rule to write: only its conditions, or null when it has none (it would start every ticket). */
export function ruleOf(draft: Required<StartRule>): StartRule | null {
  const rule: StartRule = {
    ...(draft.item_type?.trim() ? { item_type: draft.item_type.trim() } : {}),
    ...(draft.states.length ? { states: draft.states } : {}),
    ...(draft.labels_all.length ? { labels_all: draft.labels_all } : {}),
    ...(draft.labels_any.length ? { labels_any: draft.labels_any } : {}),
  };
  return Object.keys(rule).length ? rule : null;
}

/** Two rules with the same conditions, whatever the API filled in (`[]`, `null`) around them. */
export function sameRule(a: StartRule, b: StartRule): boolean {
  const said = (rule: StartRule) =>
    JSON.stringify([rule.item_type || null, rule.states ?? [], rule.labels_all ?? [], rule.labels_any ?? []]);
  return said(a) === said(b);
}

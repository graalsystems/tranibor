// SPDX-License-Identifier: Apache-2.0
import type { JsonSchema } from "@/components/schema-form";
import type { AdminAction } from "@/lib/types";

/** A row of a section's list, as the extension's route returns it. */
export type SectionRow = Record<string, unknown>;

/** The row's value at `path`, dots walking into objects; undefined when nothing is there. */
export function rowValue(row: SectionRow, path: string): unknown {
  return path
    .split(".")
    .reduce<unknown>(
      (node, key) => (node as SectionRow | null | undefined)?.[key],
      row,
    );
}

/** The row actions a row offers: those whose `when` it satisfies, and those that declare none. */
export function actionsOf(
  actions: AdminAction[] | undefined,
  row: SectionRow,
): AdminAction[] {
  return (actions ?? []).filter(
    (action) =>
      !action.when || rowValue(row, action.when.key) === action.when.equals,
  );
}

/** What a row action's form starts from: the row's values, and the secrets the row says are set. */
export type Prefill = { values: SectionRow; kept: string[] };

/**
 * The parameters an action's `prefill` names, filled from the row. A `password` parameter is never filled,
 * whatever the row holds: where it says `set`, the field is kept unless one is typed.
 */
export function prefillOf(action: AdminAction, row?: SectionRow): Prefill {
  const properties = (action.params as JsonSchema | undefined)?.properties;
  const found: Prefill = { values: {}, kept: [] };
  for (const [name, path] of Object.entries(action.prefill ?? {})) {
    const field = properties?.[name];
    const value = row && rowValue(row, path);
    if (field?.format === "password") {
      if (value === "set") found.kept.push(name);
    } else if (field && value !== undefined && value !== null) {
      found.values[name] = value;
    }
  }
  return found;
}

/** The action's form: a kept secret is not required, and its empty field says why. */
export function formOf(
  params: JsonSchema,
  kept: string[],
  placeholder: string,
): JsonSchema {
  if (kept.length === 0) return params;
  const properties = { ...params.properties };
  for (const name of kept)
    properties[name] = { ...properties[name], "x-placeholder": placeholder };
  return {
    ...params,
    properties,
    required: params.required?.filter((name) => !kept.includes(name)),
  };
}

const isEmpty = (value: unknown) =>
  value === undefined ||
  value === "" ||
  (Array.isArray(value) && value.length === 0);

/**
 * What the form sends: a value it started with and that was emptied goes as `null`, a kept secret
 * left empty does not go at all.
 */
export function sentBy(values: SectionRow, prefill: Prefill): SectionRow {
  const sent = { ...values };
  for (const name of prefill.kept) if (isEmpty(sent[name])) delete sent[name];
  for (const name of Object.keys(prefill.values))
    if (isEmpty(sent[name])) sent[name] = null;
  return sent;
}

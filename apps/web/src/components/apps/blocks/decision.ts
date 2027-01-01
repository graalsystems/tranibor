// SPDX-License-Identifier: Apache-2.0
/** What a press sends (S112-31): made in one place, for one card and for "Send all" alike. */
import type { AppCard, AppChoice, AppDecision } from "@tranibor/contracts/api";
import {
  fieldDefaults,
  fieldNames,
  type AppFieldValues,
} from "@/components/apps/fields";

export type Schema = Record<string, unknown>;

export const formOf = (choice: AppChoice): Schema | null =>
  (choice.form as Schema | undefined) ?? null;

/** The form as it opens: what the card says, over what the schema fills in. */
export function initialValues(choice: AppChoice): AppFieldValues {
  const form = formOf(choice);
  return form ? { ...fieldDefaults(form), ...(choice.values as AppFieldValues | undefined) } : {};
}

const sorted = (values: AppFieldValues) =>
  JSON.stringify(Object.entries(values).sort(([a], [b]) => (a < b ? -1 : 1)));

/** True when what would leave is not what the card opened with, in whatever order it was typed. */
export const edited = (choice: AppChoice, values: AppFieldValues): boolean =>
  sorted(values) !== sorted(initialValues(choice));

export type Written = { name: string; label: string; text: string };

/** Every word and number of the values that would leave, under the field's name, in the form's order. */
export function written(choice: AppChoice, values: AppFieldValues): Written[] {
  const form = formOf(choice);
  if (!form) return [];
  const properties = (form.properties ?? {}) as Record<string, { title?: string } | undefined>;
  return [...new Set([...fieldNames(form), ...Object.keys(values)])].flatMap((name) => {
    const value = values[name];
    if (value === undefined || value === null || value === "" || typeof value === "boolean") return [];
    const text = typeof value === "object" ? JSON.stringify(value) : String(value);
    return [{ name, label: properties[name]?.title || name, text }];
  });
}

/** The fields to draw as long texts: those that already hold one. */
export const longFields = (values: AppFieldValues): string[] =>
  Object.entries(values)
    .filter(([, v]) => typeof v === "string" && (v.length > 40 || v.includes("\n")))
    .map(([name]) => name);

export type Signed = { values: AppFieldValues; reason?: string; attested?: boolean };

/** True when the press has something to read, to write or to tick first. */
export const asksFirst = (choice: AppChoice): boolean =>
  Boolean(choice.needs_reason || choice.attest || choice.confirm);

/** The card waits for a decision and can take one. */
export const canDecide = (card: AppCard): boolean =>
  card.status === "waiting" && Boolean(card.request_id) && Boolean(card.choices?.length);

export function decisionBody(
  from: { screen: string; block: string },
  card: AppCard,
  choice: AppChoice,
  signed: Signed,
): AppDecision {
  return {
    screen: from.screen,
    block: from.block,
    choice: choice.id,
    request_id: card.request_id!,
    seen: card.seen,
    ...(formOf(choice) ? { values: signed.values } : {}),
    ...(choice.needs_reason ? { reason: signed.reason?.trim() } : {}),
    attested: Boolean(choice.attest && signed.attested),
    drawn_by: "blocks",
  };
}

// SPDX-License-Identifier: Apache-2.0
/**
 * The sentences the server wrote on a proposal, said in the person's language (S63-96, the server side
 * being S63-95). The server sends each fixed sentence as a stable key and its parameters (`Phrase`) next
 * to its English text: the key is looked up as `ask.phrase.<key>` in the catalogue, and the English text
 * is kept when the catalogue does not know the key (a newer server) or the server sent no phrase (an
 * older one, or the person's or the model's own words).
 */
import type { Phrase } from "@tranibor/contracts/api";
import { CATALOGUES, type MessageKey } from "@/lib/i18n";

type Say = (key: MessageKey, values?: Record<string, string | number>) => string;

/** What a parameter the server left empty reads as ("A ticket is created in the project"). */
const EMPTY: Readonly<Record<string, MessageKey>> = {
  where: "ask.phrase.empty.where",
  work_item: "ask.phrase.empty.work_item",
  workflow: "ask.phrase.empty.workflow",
  project: "ask.phrase.empty.project",
};

function known(key: string): key is MessageKey {
  return Object.prototype.hasOwnProperty.call(CATALOGUES.en, key);
}

/**
 * The phrase in the person's language, else `english` (the server's own text). With `locale`, a parameter
 * the manifest of a task wrote in that language (`phrase.i18n`, S63-116) replaces the English one; a region
 * (`fr-CA`) falls back to its language.
 */
export function sayPhrase(t: Say, phrase: Phrase | null | undefined, english: string, locale?: string): string {
  if (!phrase) return english;
  const key = `ask.phrase.${phrase.key}`;
  // A proposal drafted after a restricted read (`marked`, S63-126) always says so: the English text keeps its
  // own English mark (the server's summary ends with it), a translated phrase gets the catalogue's.
  if (!known(key)) return phrase.marked && !english.endsWith(MARKED_SUMMARY) ? `${english}${MARKED_SUMMARY}` : english;
  const own = locale ? (phrase.i18n?.[locale] ?? phrase.i18n?.[locale.split("-")[0] ?? ""] ?? {}) : {};
  const values: Record<string, string> = {};
  for (const [name, value] of Object.entries({ ...(phrase.params ?? {}), ...own })) {
    const empty = EMPTY[name];
    values[name] = value === "" && empty ? t(empty) : value;
  }
  const said = t(key, values);
  return phrase.marked ? `${said} [${t("ask.phrase.warning.restricted_mark").replace(/\.$/, "")}]` : said;
}

/** A label the server fixed (`label_key`), in the person's language, else its English text. */
export function sayLabel(
  t: Say,
  labelKey: string | null | undefined,
  english: string,
  params?: Record<string, string> | null,
): string {
  return labelKey ? sayPhrase(t, { key: labelKey, params: params ?? {} }, english) : english;
}

/**
 * A title the manifest of a task translated (`title_i18n`, S63-113) in the person's language, else the
 * phrase, else the English text: the language is the locale's code (`fr`), and a region (`fr-CA`) falls back
 * to its language.
 */
export function sayTitle(
  t: Say,
  locale: string,
  preview: { title: string; title_phrase?: Phrase | null; title_i18n?: Record<string, string> | null },
): string {
  const translated = preview.title_i18n ?? {};
  const own = translated[locale] ?? translated[locale.split("-")[0] ?? ""];
  return own ?? sayPhrase(t, preview.title_phrase, preview.title);
}

/** A text its source wrote in several languages (S63-186), in the person's; a region falls back to its language. */
export function sayOwn(locale: string, english: string, translated: Record<string, string> | null | undefined): string {
  return translated?.[locale] ?? translated?.[locale.split("-")[0] ?? ""] ?? english;
}

/**
 * The English mark the server appends to the summary of a proposal drafted after a restricted read, kept
 * there for the journal and an approver (`conversation_web.MARKED_SUMMARY`); a summary phrase carries
 * `marked` and `sayPhrase` says the mark in the person's language.
 */
export const MARKED_SUMMARY = " [drafted after reading restricted content]";

/** The summary without the English mark, when the action says it carries one. */
export function unmarked(summary: string, tainted: boolean | undefined): string {
  return tainted && summary.endsWith(MARKED_SUMMARY) ? summary.slice(0, -MARKED_SUMMARY.length) : summary;
}

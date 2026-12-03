// SPDX-License-Identifier: Apache-2.0
/**
 * The sentences the server wrote on a proposal, said in the person's language (S63-88, the server side
 * being S63-87). The server sends each fixed sentence as a stable key and its parameters (`Phrase`) next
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

/** The phrase in the person's language, else `english` (the server's own text). */
export function sayPhrase(t: Say, phrase: Phrase | null | undefined, english: string): string {
  if (!phrase) return english;
  const key = `ask.phrase.${phrase.key}`;
  if (!known(key)) return english;
  const values: Record<string, string> = {};
  for (const [name, value] of Object.entries(phrase.params ?? {})) {
    const empty = EMPTY[name];
    values[name] = value === "" && empty ? t(empty) : value;
  }
  return t(key, values);
}

/** A label the server fixed (`label_key`), in the person's language, else its English text. */
export function sayLabel(t: Say, labelKey: string | null | undefined, english: string): string {
  return labelKey ? sayPhrase(t, { key: labelKey }, english) : english;
}

/**
 * The English mark the server appends to the summary of a proposal drafted after a restricted read, kept
 * there for the journal and an approver (`conversation_web.MARKED_SUMMARY`); the card shows the mark in
 * the person's language instead.
 */
export const MARKED_SUMMARY = " [drafted after reading restricted content]";

/** The summary without the English mark, when the action says it carries one. */
export function unmarked(summary: string, tainted: boolean | undefined): string {
  return tainted && summary.endsWith(MARKED_SUMMARY) ? summary.slice(0, -MARKED_SUMMARY.length) : summary;
}

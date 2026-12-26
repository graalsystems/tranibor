// SPDX-License-Identifier: Apache-2.0
/**
 * The objects a message names with `@` or `/` (ADR 0361 §4, ADR 0362). In the text a mention is a readable token made from the
 * object alone (`@ACME-12`, `@billing`, `@"Billing API"`), so the box and the bubble find it again from the
 * stored mention; a mention whose token was removed from the text is not sent.
 */
import type { ConversationMessageMention, MentionKind } from "@tranibor/contracts/api";

export type Mention = ConversationMessageMention;

export const MENTIONS_MAX = 10;

/** A name written bare when it is one word of letters and digits, between quotes otherwise. */
const written = (name: string) => (/^[\p{L}\p{N}_.-]+$/u.test(name) ? name : `"${name}"`);

/** What an object is written as: a work item's or a run's key, a workflow's name, a file's last path segment. */
function nameOf({ kind, ref, title }: Mention): string {
  const first = title.split(" ")[0]!;
  if (kind === "work_item") return first;
  if (kind === "run") return /^[\p{L}\p{N}]+-\d+$/u.test(first) ? first : title;
  if (kind === "workflow") return ref.split("/").pop()!;
  if (kind === "file") return ref.split(/[/:]/).pop()!;
  return title;
}

/** A skill is written `/name` (ADR 0362 §11), anything else with `@`. */
export const tokenOf = (mention: Mention) => `${mention.kind === "skill" ? "/" : "@"}${written(nameOf(mention))}`;

/**
 * The ways an object may be written: its token, then with its kind, then with its whole reference, so that two
 * objects of one name never share a token. A skill has one: its name stands for one skill in a message.
 */
export function formsOf(mention: Mention): string[] {
  const { kind, ref } = mention;
  return kind === "skill" ? [tokenOf(mention)] : [tokenOf(mention), `@${kind}:${written(nameOf(mention))}`, `@${kind}:${written(ref)}`];
}

/** A choice of `@` as the mention the server will store: one line of title. */
export function mentionOf({ kind, ref, title }: { kind: MentionKind; ref: string; title: string }): Mention {
  return { kind, ref, title: title.replace(/\s+/g, " ").trim() };
}

export const sameObject = (a: Mention, b: Mention) => a.kind === b.kind && a.ref === b.ref;

const escaped = (token: string) => token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** `text` cut around `tokens`: the odd parts are tokens. */
function split(text: string, tokens: readonly string[]): string[] {
  if (!tokens.length) return [text];
  const any = [...tokens]
    .sort((a, b) => b.length - a.length)
    // Not inside an address or a longer key: `@ACME-1` is not found in `@ACME-12`, nor `/bug` in a path.
    .map((token) => (token.startsWith("/") ? `(?<![^\\s("'])${escaped(token)}(?![\\p{L}\\p{N}_/-])` : `(?<![\\p{L}\\p{N}_])${escaped(token)}(?![\\p{L}\\p{N}_-])`))
    .join("|");
  return text.split(new RegExp(`(${any})`, "u"));
}

/** The tokens of `text` and the object each stands for: the most precise way of writing is claimed first. */
export function tokensIn(text: string, mentions: readonly Mention[]): Map<string, Mention> {
  const found = new Set(split(text, mentions.flatMap(formsOf)).filter((_, i) => i % 2));
  const tokens = new Map<string, Mention>();
  const done = new Set<Mention>();
  for (const level of [2, 1, 0])
    for (const mention of mentions) {
      const form = formsOf(mention)[level];
      if (done.has(mention) || !form || !found.has(form) || tokens.has(form)) continue;
      tokens.set(form, mention);
      done.add(mention);
    }
  return tokens;
}

/** `text` cut around the tokens of `mentions`: the odd parts are tokens. */
export const splitByTokens = (text: string, mentions: readonly Mention[]) => split(text, [...tokensIn(text, mentions).keys()]);

/** Those of `mentions` whose token is still in the text. */
export function mentionsIn(text: string, mentions: readonly Mention[]): Mention[] {
  const named = new Set(tokensIn(text, mentions).values());
  return mentions.filter((m) => named.has(m));
}

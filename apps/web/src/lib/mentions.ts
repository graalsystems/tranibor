// SPDX-License-Identifier: Apache-2.0
/**
 * The objects a message names with `@` (ADR 0361 §4). In the text a mention is a readable token made from the
 * object alone (`@ACME-12`, `@billing`, `@"Billing API"`), so the box and the bubble find it again from the
 * stored mention; a mention whose token was removed from the text is not sent.
 */
import type { ConversationMessageMention, MentionKind } from "@tranibor/contracts/api";
import type { SearchHit } from "./search-api";

export type Mention = ConversationMessageMention;

/** The kinds of the search a message may name. */
export const MENTION_KINDS: readonly string[] = ["project", "work_item", "artifact", "knowledge_base"] satisfies MentionKind[];
export const MENTIONS_MAX = 10;

/** A work item is written by its tracker key, which begins its title; anything else by its title. */
export function tokenOf({ kind, title }: Mention): string {
  const name = kind === "work_item" ? title.split(" ")[0]! : title;
  return /^[\p{L}\p{N}_.-]+$/u.test(name) ? `@${name}` : `@"${name}"`;
}

/** A search hit as the mention the server will store: one line of title, a work item's beginning with its key. */
export function mentionOf(hit: SearchHit): Mention {
  const title = hit.kind === "work_item" ? `${hit.detail?.split(" · ")[0] ?? hit.key} ${hit.title}` : hit.title;
  return { kind: hit.kind as MentionKind, ref: hit.key, title: title.replace(/\s+/g, " ").trim() };
}

export const sameObject = (a: Mention, b: Mention) => a.kind === b.kind && a.ref === b.ref;

/** `text` cut around the tokens of `mentions`: the odd parts are tokens. */
export function splitByTokens(text: string, mentions: readonly Mention[]): string[] {
  if (!mentions.length) return [text];
  const tokens = mentions.map(tokenOf).sort((a, b) => b.length - a.length);
  const any = tokens.map((token) => token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  // Not inside an address or a longer key: `@ACME-1` is not found in `@ACME-12`.
  return text.split(new RegExp(`(?<![\\p{L}\\p{N}_])(${any})(?![\\p{L}\\p{N}_-])`, "u"));
}

/** Those of `mentions` whose token is still in the text. */
export function mentionsIn(text: string, mentions: readonly Mention[]): Mention[] {
  const written = new Set(splitByTokens(text, mentions).filter((_, i) => i % 2));
  return mentions.filter((m) => written.has(tokenOf(m)));
}

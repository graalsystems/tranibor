// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The `@` source (ADR 0362 §8 and §9): what was used last, then what the words find, kept to a kind or listed
 * inside an object. The server's choice and order are shown as they are. A name may hold spaces, so the words
 * run past one only while what they find holds them: a sentence written after `@` is never taken by Enter.
 */
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { SEARCH_DEBOUNCE_MS, useDebounced } from "@/components/search/global-search";
import { useMessages } from "@/lib/i18n";
import { listMentionables, type MentionChoice, type MentionKind } from "@/lib/mentionables-api";
import { mentionOf, splitByTokens } from "@/lib/mentions";
import type { ComposerBox } from "../composer";
import { codesInWords } from "./codes";
import { KINDS } from "./kinds";
import { plain } from "./plain";
import type { AssistChip, AssistOption, Suggestions } from "./types";

/** After a space or at the start (an e-mail address is not a mention); no space first, no line break. */
const SIGN = /(?<!\S)@((?:[^\s@][^\n@]{0,79})?)$/u;

interface Place {
  start: number | null;
  kind: MentionKind | null;
  /** The objects opened, the last one being where one is. */
  inside: MentionChoice[];
}

const NOWHERE: Place = { start: null, kind: null, inside: [] };

export function useAtSource(box: ComposerBox, org: string | undefined, project: string | null, full: (start: number) => void): Suggestions | null {
  const { text, caret, replaceRange, addMention, named } = box;
  const { t } = useMessages();
  const typed = org ? SIGN.exec(text.slice(0, caret)) : null;
  // A token already written whole is done, whatever follows it.
  const rest = typed ? splitByTokens(typed[0], named) : [];
  const at = typed && !(rest.length > 1 && rest[0] === "") ? typed : null;
  const start = at?.index ?? null;
  const [place, setPlace] = useState<Place>(NOWHERE);
  if (place.start !== null && place.start !== start) setPlace(NOWHERE);
  const { kind, inside } = place.start === start ? place : NOWHERE;
  const here = inside.at(-1);
  const within = here ? `${here.kind}:${here.ref}` : null;
  const words = (at?.[1] ?? "").replace(/^"/, "");
  const wanted = plain(words.trim());
  const spaced = /\s/.test(words);
  const debounced = useDebounced(words, SEARCH_DEBOUNCE_MS);
  const q = words ? debounced.trim() : "";
  // Words with a space that found nothing: nothing longer will, so nothing more is asked.
  const key = `${start}|${kind}|${within}`;
  const [dead, setDead] = useState<{ key: string; words: string } | null>(null);
  const over = spaced && dead?.key === key && words.startsWith(dead.words);
  const found = useQuery({
    queryKey: ["mentionables", org, q, kind, within, project],
    queryFn: ({ signal }) => listMentionables(org!, { q, kind, within, project, limit: kind || within ? 20 : 5 }, signal),
    enabled: !!at && !over,
    // The former answer is kept while the next one comes, of the same kind and place only.
    placeholderData: (former, query) => (query?.queryKey[3] === kind && query.queryKey[4] === within ? former : undefined),
  });
  if (!at || start === null || over) return null;
  // Not while the same words are only read again: what is shown answers them.
  const loading = words.trim() !== q || found.isPending || found.isPlaceholderData;
  const groups = found.data?.groups ?? [];
  const holdsWords = (title: string) => plain(title).includes(wanted);
  if (spaced && !groups.some((g) => g.items.some((c) => holdsWords(c.title)))) {
    if (!loading && !found.error && found.data) setDead({ key, words });
    return null;
  }

  const enter = (choice: MentionChoice) => {
    setPlace({ start, kind: null, inside: [...inside, choice] });
    replaceRange(start + 1, caret, "");
  };
  const back = () => {
    setPlace({ start, kind: null, inside: inside.slice(0, -1) });
    replaceRange(start + 1, caret, "");
  };
  const keep = (next: MentionKind | null) => setPlace({ start, kind: next, inside });
  const label = (of: MentionKind) => (KINDS[of] ? t(KINDS[of][1]) : of);

  const options: AssistOption[] = [];
  for (const group of groups) {
    for (const choice of group.items)
      options.push({
        id: `${choice.kind}:${choice.ref}`,
        title: choice.title,
        detail: choice.layout ? t(`ask.artifactLayout.${choice.layout}`) : [...codesInWords(choice.kind, choice.codes ?? [], t), choice.detail].filter(Boolean).join(" · "),
        group: label(group.kind),
        icon: KINDS[choice.kind]?.[0],
        verbatim: true,
        open: choice.opens ? () => enter(choice) : undefined,
        pick() {
          const token = addMention(mentionOf(choice));
          if (token === null) return full(start);
          replaceRange(start, caret, token + (text[caret] === " " ? "" : " "));
        },
      });
    if (group.more && !kind)
      options.push({ id: `more:${group.kind}`, title: t("ask.mention.more", { kind: label(group.kind) }), group: label(group.kind), pick: () => keep(group.kind) });
  }
  const kinds = found.data?.kinds ?? [];
  const chips: AssistChip[] = kinds.length
    ? [null, ...kinds].map((k) => ({ id: `kind:${k ?? "all"}`, label: k ? label(k) : t("ask.mention.all"), kept: k === kind, pick: () => keep(k === kind ? null : k) }))
    : [];
  return {
    start,
    from: start + 1 + (at[1]!.length - words.length),
    label: t("ask.mention.list"),
    chips,
    options,
    head: here ? { title: t("ask.mention.inside", { name: here.title }), back } : null,
    foot: t("ask.mention.keys"),
    status: found.error ? t("ask.mention.failed") : options.length ? null : loading ? t("shell.search.searching") : words || kind || within ? t("shell.search.nothing") : t("ask.mention.type"),
    holds: loading,
    fits: loading ? (option) => holdsWords(option.title) : undefined,
    takes: spaced ? (option) => !/\s$/.test(words) && holdsWords(option.title) : undefined,
    close: () => setPlace(NOWHERE),
  };
}

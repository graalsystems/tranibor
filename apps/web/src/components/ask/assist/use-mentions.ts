// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRef } from "react";
import { formsOf, mentionsIn, MENTIONS_MAX, sameObject, tokenOf, tokensIn, type Mention } from "@/lib/mentions";
import { keepUnsent, unsent } from "@/lib/unsent";

function kept(key: string): Mention[] {
  try {
    return JSON.parse(unsent(key) || "[]") as Mention[];
  } catch {
    return [];
  }
}

/**
 * The objects picked for a box, kept beside its unsent text (`key`, as the text's). One whose token left the text
 * stays here unsent, so a message given back to the box finds its mentions again. Read in handlers only.
 */
export function useMentions(key: string | undefined, initial: readonly Mention[] = []) {
  const held = useRef(new Map<string, readonly Mention[]>([["", initial]]));
  const at = key ? `${key}~mentions` : "";
  const all = () => held.current.get(at) ?? kept(at);
  function put(mention: Mention, among: readonly Mention[]) {
    // The last few only: a mention of a message long sent is of no use.
    const next = [...among.filter((m) => !sameObject(m, mention)), mention].slice(-3 * MENTIONS_MAX);
    held.current.set(at, next);
    if (at) keepUnsent(at, JSON.stringify(next));
  }
  const keep = (mention: Mention) => put(mention, all());
  return {
    keep,
    /** What goes with `text`. */
    of: (text: string) => mentionsIn(text, all()).slice(0, MENTIONS_MAX),
    /**
     * A mention picked while writing `text`: the token to write for it, or null when the message already names as
     * many as it may. An object of a name already taken is written with its kind.
     */
    add(mention: Mention, text: string): string | null {
      const tokens = tokensIn(text, all());
      const named = [...tokens.values()];
      const held = [...tokens].find(([, m]) => sameObject(m, mention));
      if (!held && named.length >= MENTIONS_MAX) return null;
      const token = held?.[0] ?? formsOf(mention).find((form) => !tokens.has(form)) ?? tokenOf(mention);
      // One of the same name that left the text would come back with this one's token; a skill's name is the last chosen.
      put(
        mention,
        all().filter((m) => (mention.kind !== "skill" && named.includes(m)) || !formsOf(m).includes(token)),
      );
      return token;
    },
  };
}

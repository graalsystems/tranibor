// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRef } from "react";
import { mentionsIn, MENTIONS_MAX, sameObject, tokenOf, type Mention } from "@/lib/mentions";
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
    /** A mention picked while writing `text`: false when the message already names as many as it may. */
    add(mention: Mention, text: string): boolean {
      const named = mentionsIn(text, all());
      if (named.length >= MENTIONS_MAX && !named.some((m) => sameObject(m, mention))) return false;
      // One of the same name that left the text would come back with this one's token.
      put(mention, all().filter((m) => named.includes(m) || tokenOf(m) !== tokenOf(mention)));
      return true;
    },
  };
}

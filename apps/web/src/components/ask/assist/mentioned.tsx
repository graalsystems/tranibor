// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { api } from "@/lib/api";
import { MENTION_KINDS, splitByTokens, tokenOf, type Mention } from "@/lib/mentions";
import { hitHref, type SearchKind } from "@/lib/search-api";

const LINK = "font-medium text-primary-text underline underline-offset-2";

/** A mention in a person's bubble: a link to the object's page, or its token alone when the page is not known. */
function MentionLink({ mention, token }: { mention: Mention; token: string }) {
  const workItem = mention.kind === "work_item";
  // A work item's page is under its project, which the mention does not carry: read it (as a decision does).
  const item = useQuery({ queryKey: ["work-item", mention.ref], queryFn: () => api.workItem(mention.ref), enabled: workItem, retry: false });
  if (!MENTION_KINDS.includes(mention.kind) || (workItem && !item.data?.project_slug)) return token;
  return (
    <Link className={LINK} title={mention.title} href={hitHref({ kind: mention.kind as SearchKind, key: mention.ref, title: mention.title, project: item.data?.project_slug }, "")}>
      {token}
    </Link>
  );
}

/** What the person wrote, the objects it names drawn as links. */
export function Mentioned({ text, mentions = [] }: { text: string; mentions?: readonly Mention[] }) {
  return splitByTokens(text, mentions).map((part, index) => {
    const mention = index % 2 ? mentions.find((m) => tokenOf(m) === part) : undefined;
    return mention ? <MentionLink key={index} mention={mention} token={part} /> : part;
  });
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Wand } from "lucide-react";
import Link from "next/link";
import { useContext } from "react";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { splitByTokens, tokensIn, type Mention } from "@/lib/mentions";
import { hitHref, type SearchKind } from "@/lib/search-api";
import { MentionOrg } from "./composer-assist";

const LINK = "font-medium text-primary-text underline underline-offset-2";

/** The kinds whose page is addressed by the reference alone. */
const BY_REF: readonly string[] = ["project", "artifact", "knowledge_base", "agent", "assistant", "connector", "member"] satisfies SearchKind[];

/** A mention in a person's bubble: a link to the object's page, or its token alone when there is no page to name. */
function MentionLink({ mention: { kind, ref, title }, token }: { mention: Mention; token: string }) {
  const org = useContext(MentionOrg) ?? "";
  // A work item's page and a run's are under their project, which the mention does not carry: read it.
  const item = useQuery({ queryKey: ["work-item", ref], queryFn: () => api.workItem(ref), enabled: kind === "work_item", retry: false });
  const run = useQuery({ queryKey: ["run", ref], queryFn: () => api.run(ref), enabled: kind === "run", retry: false });
  const [project, name] = ref.split("/");
  const id = encodeURIComponent(ref);
  let href: string | undefined;
  if (BY_REF.includes(kind)) href = hitHref({ kind: kind as SearchKind, key: ref, title }, org);
  else if (kind === "work_item" && item.data?.project_slug) href = hitHref({ kind, key: ref, title, project: item.data.project_slug }, org);
  else if (kind === "run" && run.data?.project_slug) href = `/p/${encodeURIComponent(run.data.project_slug)}/runs/${id}`;
  else if (kind === "workflow" && name) href = hitHref({ kind, key: name, title, project }, org);
  else if (kind === "discussion") href = `/ask/${id}`;
  else if (kind === "plugin") href = `/library/plugins/${id}`;
  if (!href) return token;
  return (
    <Link className={LINK} title={title} href={href}>
      {token}
    </Link>
  );
}

/** A skill the message followed, with the version the server kept. Its page is addressed by name, not by id: no link. */
function SkillChip({ mention, token }: { mention: Mention; token: string }) {
  const { t } = useMessages();
  return (
    <span data-testid="skill-chip" className="inline-flex items-center gap-1 rounded border border-primary-line bg-primary-subtle px-1.5 align-baseline text-[13px] font-medium text-primary-text">
      <Wand aria-hidden className="size-3" />
      {token}
      {mention.version ? <span className="text-xs font-normal">{t("ask.skill.version", { n: mention.version })}</span> : null}
    </span>
  );
}

/** What the person wrote, the objects it names drawn as links. */
export function Mentioned({ text, mentions = [] }: { text: string; mentions?: readonly Mention[] }) {
  const tokens = tokensIn(text, mentions);
  return splitByTokens(text, mentions).map((part, index) => {
    const mention = index % 2 ? tokens.get(part) : undefined;
    if (!mention) return part;
    const Drawn = mention.kind === "skill" ? SkillChip : MentionLink;
    return <Drawn key={index} mention={mention} token={part} />;
  });
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { MemoryProposals } from "@/components/assistants/assistant-memory";
import { AskThread } from "@/components/ask/ask-thread";
import { ProposalCard, ProposalReceipt } from "@/components/ask/proposal-card";
import { OrgPageHeader } from "@/components/org-page-header";
import { Card, ReadState, buttonClasses } from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { isResearchProposal } from "@/lib/research";

/**
 * A conversation: the discussion (`AskThread`), the changes waiting for the person's decision
 * and what the assistant proposes to remember. `assistant` (`org/slug`) tells which memory to show.
 */
export function ConversationView({ id, assistant }: { id: string; assistant?: string }) {
  const { t } = useMessages();
  const conversation = useQuery({ queryKey: ["conversation", id], queryFn: () => assistantsApi.conversation(id) });
  const actions = useQuery({ queryKey: ["conversation-actions", id], queryFn: () => assistantsApi.conversationActions(id) });
  const mine = useQuery({ queryKey: ["my-assistants"], queryFn: assistantsApi.myAssistants });
  // The conversation carries its organisation and its assistant; `?assistant=org/slug` stays as a hint
  // for a conversation read before the API said it.
  const [hintOrg, hintSlug] = (assistant ?? "").split("/");
  const org = conversation.data?.org ?? hintOrg;
  const slug = conversation.data?.assistant ?? hintSlug;
  const known = (mine.data?.items ?? []).find((a) => a.org === org && a.slug === slug);
  // Research proposals are offered by AskThread itself (the side panel shows them too).
  const waiting = (actions.data?.items ?? []).filter((a) => a.status === "proposed" && !isResearchProposal(a));
  const done = (actions.data?.items ?? []).filter((a) => a.status === "executed" && a.receipt && !isResearchProposal(a));
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={conversation.data?.title ?? t("ask.conversation")}
        eyebrow={t("ask.title")}
        actions={
          <Link href="/ask" className={buttonClasses("secondary")}>
            {t("ask.allConversations")}
          </Link>
        }
      />
      <ReadState lecture={conversation} quoi={t("ask.thisConversation")} />
      <AskThread id={id} conversation={conversation.data} />
      {waiting.map((a) => (
        <ProposalCard
          key={a.id}
          action={a}
          onConfirm={async (edits) => {
            await assistantsApi.confirmAction(id, a.id, edits);
            await actions.refetch();
          }}
          onCancel={async (reason) => {
            await assistantsApi.refuseAction(id, a.id, reason);
            await actions.refetch();
          }}
        />
      ))}
      {done.length > 0 && (
        <Card padding="sm" title={t("proposal.doneHeading")}>
          <ul className="space-y-1 text-sm">
            {done.map((a) => (
              <li key={a.id}>
                <ProposalReceipt action={a} />
              </li>
            ))}
          </ul>
        </Card>
      )}
      {known && <MemoryProposals org={known.org} slug={known.slug} spaces={(known.memory_spaces ?? []).map((s) => s.name)} />}
    </div>
  );
}

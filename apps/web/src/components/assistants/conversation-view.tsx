// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { MemoryProposals } from "@/components/assistants/assistant-memory";
import { AskThread } from "@/components/ask/ask-thread";
import { ArtifactPanel } from "@/components/ask/artifact-panel";
import { useArtifactPreview } from "@/components/ask/use-artifact-preview";
import { ProposalCard, ProposalReceipt } from "@/components/ask/proposal-card";
import { Card, ReadState } from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { useHeldActions } from "@/lib/interface-held";
import { unsentForAccount } from "@/lib/assistants";
import { isResearchProposal } from "@/lib/research";

/**
 * A conversation: the discussion (`AskThread`), the changes waiting for the person's decision
 * and what the assistant proposes to remember. `assistant` (`org/slug`) tells which memory to show.
 * S63-91: a slim head (the title; on a small screen, the way back to the list) over the reading column, and the
 * proposals at the end of the thread, above the box, rather than under it. An artifact an answer wrote is
 * previewed in a panel on the right, beside the discussion (S95-03, ADR 0295).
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
  const preview = useArtifactPreview(conversation.data);
  // What a service's card is asking the person now is asked there (ADR 0353), not a second time here.
  const held = useHeldActions();
  // Research proposals are offered by AskThread itself (the side panel shows them too).
  // A confirmed write the source never received for want of the person's account stays a card (S63-121).
  const waiting = (actions.data?.items ?? []).filter(
    (a) => (a.status === "proposed" || unsentForAccount(a) !== null) && !isResearchProposal(a) && !held.has(a.id),
  );
  const done = (actions.data?.items ?? []).filter((a) => a.status === "executed" && a.receipt && !isResearchProposal(a));
  return (
    // The discussion fills the column Ask's layout gives it, so its box sits at the bottom of the window even when
    // the discussion is one exchange long (S63-91).
    <div data-ask-discussion className="flex flex-1 flex-col">
      <header className="mx-auto mb-4 flex w-full max-w-3xl items-center gap-1">
        <Link
          href="/ask"
          aria-label={t("ask.allConversations")}
          title={t("ask.allConversations")}
          className="-ml-2 inline-flex size-8 items-center justify-center rounded text-ink-muted hover:bg-surface-muted hover:text-ink lg:hidden"
        >
          <ArrowLeft size={16} aria-hidden />
        </Link>
        <h1 className="min-w-0 flex-1 truncate text-base font-semibold text-ink">{conversation.data?.title ?? t("ask.conversation")}</h1>
      </header>
      {conversation.data?.placement === "personal_runner" && (
        <p data-testid="conversation-placement" className="mx-auto w-full max-w-3xl text-sm text-ink-muted">
          {t("ask.placement.runner")}
        </p>
      )}
      <ReadState lecture={conversation} quoi={t("ask.thisConversation")} />
      <AskThread
        id={id}
        conversation={conversation.data}
        onOpenArtifact={preview.show}
        openArtifact={preview.artifact && preview.version !== null ? { id: preview.artifact.id, version: preview.version } : null}
        after={
          waiting.length + done.length > 0 || known ? (
            <div className="space-y-4 pb-6">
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
          ) : undefined
        }
      />
      {preview.artifact && preview.version !== null && (
        <ArtifactPanel
          artifact={preview.artifact}
          version={preview.version}
          latest={preview.latest}
          asked={preview.asked}
          onSelect={preview.show}
          onClose={preview.close}
        />
      )}
    </div>
  );
}

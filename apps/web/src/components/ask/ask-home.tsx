// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Card, ErrorNote } from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import type { MeDto } from "@/lib/types";
import { Composer } from "./composer";
import { handFirstQuestion } from "./first-question";
import { SuggestionChips } from "./suggestions";
import { useWaiting, WaitingItems } from "./waiting";

/** The strip shows this many of what waits; the badge's popover lists the page. */
export const STRIP_ITEMS = 3;

/** The first word of the person's name, else the part of their address before the `@`. */
export function firstName(me: Pick<MeDto, "display_name" | "email">): string {
  const name = me.display_name?.trim();
  return name ? name.split(/\s+/)[0]! : me.email.split("@")[0]!;
}

/**
 * The home's Ask box: "Hello <first name>", the field to ask in, what needs the person's OK and four
 * questions computed from their state (no model is called to show them). Asking, or choosing a question,
 * opens a discussion and goes to it with the question as its first message (handed over in this tab, never in
 * the address: `first-question.ts`).
 */
export function AskHome({ me, org }: { me: Pick<MeDto, "display_name" | "email">; org: string }) {
  const { t } = useMessages();
  const router = useRouter();
  const waiting = useWaiting(org);
  const suggestions = useQuery({ queryKey: ["me-suggestions", org], queryFn: () => assistantsApi.suggestions({ org }), staleTime: 60_000 });
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function ask(question: string) {
    if (opening) return;
    setOpening(true);
    setError(null);
    try {
      const conversation = await assistantsApi.openDiscussion({ org });
      handFirstQuestion(conversation.id, question);
      router.push(`/ask/${encodeURIComponent(conversation.id)}`);
    } catch (failure) {
      setError(t("ask.home.openFailedReason", { reason: failure instanceof Error ? failure.message : String(failure) }));
      setOpening(false);
    }
  }

  return (
    <section aria-labelledby="ask-home-title" className="space-y-4">
      <h1 id="ask-home-title" className="text-2xl font-semibold text-ink">
        {t("ask.home.hello", { name: firstName(me) })}
      </h1>
      <Composer onSend={(text) => void ask(text)} hint={false} placeholder={t("ask.home.askPlaceholder")} sendLabel={t("ask.home.ask")} />
      {opening && <p role="status" className="text-sm text-ink-muted">{t("ask.home.opening")}</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
      {waiting.data && waiting.data.count > 0 && (
        <Card padding="sm" eyebrow={t("ask.home.needsOk")}>
          <WaitingItems list={waiting.data} max={STRIP_ITEMS} />
        </Card>
      )}
      <SuggestionChips items={suggestions.data?.items ?? []} disabled={opening} onChoose={(text) => void ask(text)} />
    </section>
  );
}

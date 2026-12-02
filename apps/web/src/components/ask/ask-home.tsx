// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Card, ErrorNote } from "@/components/ui";
import { assistantsApi, type Suggestion } from "@/lib/assistants-api";
import { CATALOGUES, useMessages, type MessageKey } from "@/lib/i18n";
import type { MeDto } from "@/lib/types";
import { Composer } from "./composer";
import { useWaiting, WaitingItems } from "./waiting";

/** The strip shows this many of what waits; the badge's popover lists the page. */
export const STRIP_ITEMS = 3;

/** The first word of the person's name, else the part of their address before the `@`. */
export function firstName(me: Pick<MeDto, "display_name" | "email">): string {
  const name = me.display_name?.trim();
  return name ? name.split(/\s+/)[0]! : me.email.split("@")[0]!;
}

/** The sentence of a suggestion in the person's language, or null for a key this client does not know. */
export function suggestionText(t: (key: MessageKey, values?: Record<string, string | number>) => string, s: Suggestion): string | null {
  const key = `ask.suggest.${s.key}`;
  if (!(key in CATALOGUES.en)) return null;
  return t(key as MessageKey, s.params);
}

/**
 * The home's Ask box: "Hello <first name>", the field to ask in, what needs the person's OK and four
 * questions computed from their state (no model is called to show them). Asking, or choosing a question,
 * opens a discussion and goes to it with the question as its first message.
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
      router.push(`/ask/${encodeURIComponent(conversation.id)}?q=${encodeURIComponent(question)}`);
    } catch (failure) {
      setError(t("ask.home.openFailed", { reason: failure instanceof Error ? failure.message : String(failure) }));
      setOpening(false);
    }
  }

  const chips = (suggestions.data?.items ?? []).flatMap((s) => {
    const text = suggestionText(t, s);
    return text ? [{ key: `${s.key}:${JSON.stringify(s.params)}`, text }] : [];
  });

  return (
    <section aria-labelledby="ask-home-title" className="space-y-4">
      <h1 id="ask-home-title" className="text-2xl font-semibold text-ink">
        {t("ask.home.hello", { name: firstName(me) })}
      </h1>
      <Composer onSend={(text) => void ask(text)} hint={false} placeholder={t("ask.home.placeholder")} sendLabel={t("ask.home.ask")} />
      {opening && <p role="status" className="text-sm text-ink-muted">{t("ask.home.opening")}</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
      {waiting.data && waiting.data.count > 0 && (
        <Card padding="sm" eyebrow={t("ask.home.needsOk")}>
          <WaitingItems list={waiting.data} max={STRIP_ITEMS} />
        </Card>
      )}
      {chips.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label={t("ask.home.suggestions")}>
          {chips.map((chip) => (
            <li key={chip.key}>
              <button
                type="button"
                disabled={opening}
                onClick={() => void ask(chip.text)}
                className="rounded-pill border border-line px-3 py-1.5 text-left text-sm text-ink hover:bg-surface-muted disabled:opacity-60 pointer-coarse:min-h-11"
              >
                {chip.text}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

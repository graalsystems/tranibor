// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { startConnection } from "@/components/assistants/connected-accounts";
import { SourceName } from "@/components/source-name";
import { assistantsApi, type ConversationSource } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * The MCP servers a discussion may use as the person (S63-119, ADR 0277): with `conversation`, its own rules apply
 * (empty unless it runs the house assistant); with `org` alone, what the organisation has opened. Read once a minute
 * at most; a failure leaves the sources out rather than showing an error where nothing was asked.
 */
export function useConversationSources(where: {
  conversation?: string | null;
  org?: string | null;
}) {
  const conversation = where.conversation ?? null;
  const org = conversation ? null : (where.org ?? null);
  return useQuery({
    queryKey: ["conversation-sources", conversation, org],
    queryFn: () => assistantsApi.conversationSources({ conversation, org }),
    staleTime: 60_000,
    retry: false,
    enabled: Boolean(conversation || org),
  });
}

/** The key of the verb a source's button carries: sign in again for the platform's own sign-in, give a token for a
 * source that reads with the member's own token (ADR 0334 §10), else connect. */
export function sourceActionKey(
  source: ConversationSource,
): "connect" | "signin" | "reconnect" | "secret" {
  if (source.state === "reconnect") return "reconnect";
  if (source.identity === "member_secret") return "secret";
  return source.identity === "user_exchange" ? "signin" : "connect";
}

/** A source that reads with the member's own token is fixed in My account, where the member types it: no
 * connection to start. True when it went there. */
export function giveTheToken(source: ConversationSource): boolean {
  if (source.identity !== "member_secret") return false;
  window.location.assign(source.connect_url ?? "/account#connector-secrets");
  return true;
}

/** The sources whose next call would be refused for want of a connection. */
export const needsConnection = (source: ConversationSource): boolean =>
  source.state !== "ready";

/**
 * The sources of a discussion, listed in the box's + menu (S63-119, S63-173), with a Connect button per source that
 * brings the person back to this discussion (`returnTo`).
 */
export function SourcesList({
  items,
  returnTo,
}: {
  items: ConversationSource[];
  returnTo?: string | null;
}) {
  const { t } = useMessages();
  const { org } = useSession();
  const [error, setError] = useState<string | null>(null);
  // It replaces the menu it is opened from: the focus, on an entry now gone, comes here.
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => root.current?.focus(), []);

  async function connect(source: ConversationSource) {
    setError(null);
    if (giveTheToken(source)) return;
    try {
      await startConnection(source.connector, org as string, returnTo ?? null);
    } catch (cause) {
      setError(
        t("ask.sourcesFailed", {
          reason: cause instanceof Error ? cause.message : source.connector,
        }),
      );
    }
  }

  return (
        <div
          ref={root}
          tabIndex={-1}
          className="space-y-1 focus:outline-none"
          data-testid="sources-list"
        >
          <p className="px-2 pt-1 text-xs font-medium text-ink-muted">
            {t("ask.sourcesTitle")}
          </p>
          <p className="px-2 pb-1.5 text-xs text-ink-muted">
            {t("ask.sourcesIntro")}
          </p>
          {error && (
            <p
              role="alert"
              className="px-2 text-xs text-[var(--tranibor-danger,#b91c1c)]"
            >
              {error}
            </p>
          )}
          {items.map((source) => (
            <div
              key={source.connector}
              className="flex items-center justify-between gap-2 rounded px-2 py-1.5"
              data-testid={`source-${source.connector}`}
            >
              <span className="min-w-0">
                <span className="block truncate text-sm text-ink">
                  <SourceName title={source.title} url={source.website_url} />
                </span>
                <span className="block text-xs text-ink-muted">
                  {t(`ask.sourcesState.${source.state}`)} ·{" "}
                  {t("ask.sourcesTools", { n: source.tools })}
                </span>
              </span>
              {needsConnection(source) && (
                <button
                  type="button"
                  className="shrink-0 rounded border border-line px-2 py-1 text-xs hover:bg-surface-muted"
                  aria-label={t("ask.sourcesActionFor", {
                    action: t(`ask.sourcesAction.${sourceActionKey(source)}`),
                    name: source.title,
                  })}
                  onClick={() => void connect(source)}
                >
                  {t(`ask.sourcesAction.${sourceActionKey(source)}`)}
                </button>
              )}
            </div>
          ))}
        </div>
  );
}

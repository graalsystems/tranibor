// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Plug } from "lucide-react";
import { useState } from "react";
import { startConnection } from "@/components/assistants/connected-accounts";
import { Popover } from "@/components/popover";
import { SourceName } from "@/components/source-name";
import { assistantsApi, type ConversationSource } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * The MCP servers a discussion may use as the person (S63-119, ADR 0277): with `conversation`, its own rules apply
 * (empty unless it runs the house assistant); with `org` alone, what the organisation has opened. Read once a minute
 * at most; a failure leaves the chip out rather than showing an error where nothing was asked.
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
 * The sources of a discussion as a chip in the composer, beside the model's (S63-119): the count of sources Ask can
 * use, a warning dot when one needs the person to connect, and a list with a Connect button per source that brings
 * her back to this discussion (`returnTo`). Hidden when there is none to show or the read failed.
 */
export function SourcesChip({
  conversation,
  returnTo,
  disabled = false,
}: {
  conversation?: string | null;
  returnTo?: string | null;
  disabled?: boolean;
}) {
  const { t } = useMessages();
  const { org } = useSession();
  const sources = useConversationSources({ conversation, org });
  const [error, setError] = useState<string | null>(null);
  const items = sources.data?.items ?? [];
  if (sources.isError || items.length === 0) return null;
  const missing = items.filter(needsConnection).length;
  const label =
    missing > 0
      ? t("ask.sourcesChipWarn", { n: items.length, missing })
      : t("ask.sourcesChip", { n: items.length });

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
    <Popover
      label={t("ask.sourcesTitle")}
      placement="above"
      className="w-[min(22rem,calc(100vw-2rem))] p-1.5"
      rootClassName="min-w-0"
      trigger={
        <button
          type="button"
          disabled={disabled}
          aria-label={label}
          title={label}
          data-testid="sources-chip"
          className={cn(
            "relative inline-flex h-8 max-w-full items-center gap-1.5 rounded px-2.5 text-xs font-medium text-ink-muted transition-colors sm:max-w-48",
            "hover:bg-surface-muted hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 pointer-coarse:h-10",
          )}
        >
          <Plug size={14} aria-hidden className="shrink-0" />
          <span className="hidden truncate sm:inline">
            {t("ask.sourcesChipWord")}
          </span>
          {/* The word and the count read "Sources 1", which the accessible name begins with (axe's
              label-content-name-mismatch); a lone space takes no room between flex items. */}{" "}
          <span aria-hidden data-testid="sources-count">
            {items.length}
          </span>
          {missing > 0 && (
            <span
              aria-hidden
              data-testid="sources-warning"
              className="size-2 shrink-0 rounded-pill bg-[var(--tranibor-warn,#d97706)]"
            />
          )}
          <ChevronDown size={12} aria-hidden className="shrink-0" />
        </button>
      }
    >
      {() => (
        <div
          className="max-h-96 space-y-1 overflow-y-auto"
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
      )}
    </Popover>
  );
}

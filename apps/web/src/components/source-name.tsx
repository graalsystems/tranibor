// SPDX-License-Identifier: Apache-2.0
"use client";

import { QueryClientContext } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useContext } from "react";
import type { ConversationSourceList } from "@/lib/assistants-api";
import { serviceName } from "@/lib/assistants";
import { useMessages } from "@/lib/i18n";

/** An address safe to follow: the API already refuses the rest, a link never relies on it alone. */
export function webAddress(url: string | null | undefined): string | null {
  return url && /^https?:\/\//i.test(url) ? url : null;
}

/**
 * The name people read of a source or a connector (ADR 0292), as a link to its application in a new tab when it
 * has an address, plain text otherwise.
 */
export function SourceName({ title, url }: { title: string; url?: string | null }) {
  const { t } = useMessages();
  const href = webAddress(url);
  if (!href) return <span data-verbatim>{title}</span>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex max-w-full items-center gap-1 underline-offset-2 hover:underline"
      title={t("ask.sourcesOpen", { name: title })}
    >
      <span className="truncate" data-verbatim>
        {title}
      </span>
      <ExternalLink size={12} aria-hidden className="shrink-0 text-ink-muted" />
      <span className="sr-only">{t("ask.sourcesNewTab")}</span>
    </a>
  );
}

/**
 * The name of a connector a discussion speaks of: the one the sources already read give it, else its technical
 * name in words. It reads no more than the page did, so it never delays the sentence it is in.
 */
export function useSourceTitle(): (connector: string) => string {
  const client = useContext(QueryClientContext);
  return (connector) => {
    for (const [, read] of client?.getQueriesData<ConversationSourceList>({ queryKey: ["conversation-sources"] }) ?? []) {
      const found = read?.items?.find((s) => s.connector === connector);
      if (found && found.title !== connector) return found.title;
    }
    return serviceName(connector);
  };
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import type { ArtifactTicketSource } from "@/lib/assistants-api";
import { useMessages, type MessageKey } from "@/lib/i18n";

/** The outputs of a ticket the person shares (S95-11): read again by whoever shares, publishes or stops sharing. */
export const artifactSharesKey = (item: string) => ["artifact-shares", item] as const;

/**
 * The ticket's output an artifact is a copy of, as sharing needs it: every version it names is the TICKET's, which
 * the copy's own numbers do not follow. `item` is null once its owner no longer reads the ticket.
 */
export type CopiedOutput = {
  item: string | null;
  output: string;
  latest: number | null;
  published: number | null;
  /** The ticket was marked by restricted content since: its readers read nothing until the owner confirms. */
  suspended: boolean;
};

export const copiedOutputOf = (source: ArtifactTicketSource): CopiedOutput => ({
  item: source.work_item_id ?? null,
  output: source.output,
  latest: source.latest_version ?? null,
  published: source.published_version ?? null,
  suspended: source.suspended === true,
});

/** What the readers of a copy see now, in one line: which version of the ticket, and whether it moved since. */
export function sharedStateOf(copy: CopiedOutput, t: (key: MessageKey, values?: Record<string, string | number>) => string): string {
  if (copy.suspended) return t("shell.artifacts.output.suspended");
  if (copy.published === null) return t("shell.artifacts.output.unpublished");
  if (copy.latest !== null && copy.latest !== copy.published) return t("shell.artifacts.output.behind", { published: copy.published, n: copy.latest });
  return t("shell.artifacts.output.shared", { n: copy.published });
}

/** The way back to the ticket from a copy of one of its outputs, its owner's alone: a reader is never given a `source`. */
export function TicketLink({ source }: { source: ArtifactTicketSource }) {
  const { t } = useMessages();
  if (!source.work_item_id || !source.project) return <span className="text-ink-muted">{t("shell.artifacts.ticketClosed")}</span>;
  return (
    <Link href={`/p/${encodeURIComponent(source.project)}/items/${encodeURIComponent(source.work_item_id)}`} title={source.title ?? undefined}>
      {t("shell.artifacts.openTicket", { key: source.key ?? source.work_item_id })}
    </Link>
  );
}

/** In its owner's viewer: which output of which ticket, at which version, the artifact was copied from. */
export function CopiedFrom({ source }: { source: ArtifactTicketSource }) {
  const { t } = useMessages();
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted" data-testid="copied-from">
      <span>{t("shell.artifacts.output.copyOf", { output: source.output, n: source.version ?? "" })}</span>
      <TicketLink source={source} />
    </p>
  );
}

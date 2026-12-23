// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { layoutOf, shownOf, titleOf, formatOf } from "@/components/ask/artifact-cards";
import { MY_ARTIFACTS_KEY } from "@/components/ask/artifact-keys";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import { DataTable, type DataColumn } from "@/components/data-table";
import { iconOf } from "@/components/file-viewer";
import { Badge, buttonClasses, ErrorNote, ReadState } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { assistantsApi, type ArtifactHead } from "@/lib/assistants-api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import { TicketLink } from "./copied-from";
import { artifactHref } from "./shared-with-me";

/** The page of the list the server gives at a time (ADR 0206): Next on the last one loaded asks for the following. */
const PAGE = 50;

/**
 * The artifacts the person kept (S95-04, ADR 0295 §6), the last written first: each with its layout, its latest
 * version and when it was last written. A row opens the artifact's own page (S91-38), as a row of what is shared
 * with the person does. Its discussion is offered while it still exists. Ticked ones stop being kept, or are erased after a confirmation; stopping to keep one whose
 * discussion is gone is refused by the server, and the refusal is said. The list is a component of its own: the
 * page will hold a second one, what is shared with the person (S95-07).
 */
export function KeptArtifacts() {
  const { t } = useMessages();
  const client = useQueryClient();
  const kept = useInfiniteQuery({
    queryKey: [...MY_ARTIFACTS_KEY, "kept"],
    queryFn: ({ pageParam }) => assistantsApi.myArtifacts({ kept: true, cursor: pageParam, limit: PAGE }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  const rows = kept.data?.pages.flatMap((page) => page.items) ?? [];
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  const refresh = () => client.invalidateQueries({ queryKey: MY_ARTIFACTS_KEY });

  const columns: DataColumn<ArtifactHead>[] = [
    {
      key: "title",
      header: t("shell.artifacts.col.title"),
      cell: (head) => {
        const Icon = iconOf(shownOf(head, formatOf(head)));
        return (
          <span className="flex flex-wrap items-center gap-2">
            <Icon aria-hidden className="size-4 shrink-0 text-ink-muted" strokeWidth={1.75} />
            <span className="min-w-0 truncate" data-verbatim>
              {titleOf(head)}
            </span>
            {head.restricted && (
              <Badge tone="warn" title={t("ask.artifactRestrictedWhy")}>
                {t("ask.artifactRestricted")}
              </Badge>
            )}
          </span>
        );
      },
      sortValue: titleOf,
    },
    {
      key: "layout",
      header: t("shell.artifacts.col.layout"),
      cell: (head) => t(`ask.artifactLayout.${layoutOf(head)}`),
      sortValue: (head) => t(`ask.artifactLayout.${layoutOf(head)}`),
    },
    {
      key: "version",
      header: t("shell.artifacts.col.version"),
      cell: (head) => (head.version == null ? "—" : t("ask.artifactVersionN", { n: head.version })),
      sortValue: (head) => head.version,
    },
    {
      key: "written",
      header: t("shell.artifacts.col.written"),
      className: "text-xs",
      cell: (head) => shortDate(head.updated_at),
      sortValue: (head) => head.updated_at,
    },
    {
      key: "discussion",
      header: t("shell.artifacts.col.discussion"),
      className: "text-xs",
      cell: (head) =>
        head.source ? (
          <TicketLink source={head.source} />
        ) : head.origin_exists ? (
          <Link href={`/ask/${encodeURIComponent(head.origin)}`}>{t("shell.artifacts.openDiscussion")}</Link>
        ) : (
          <span className="text-ink-muted">{t("shell.artifacts.discussionErased")}</span>
        ),
    },
  ];

  return (
    <section className="space-y-3" aria-label={t("shell.artifacts.kept")}>
      {outcome && <BulkOutcomeNote outcome={outcome} testId="artifacts-outcome" />}
      {kept.error ? (
        <ErrorNote>{String(kept.error)}</ErrorNote>
      ) : !kept.data ? (
        <ReadState lecture={kept} quoi={t("shell.artifacts.read")} />
      ) : (
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(head) => head.id}
          rowHref={(head) => artifactHref(head.id)}
          searchText={(head) => [titleOf(head), head.name, t(`ask.artifactLayout.${layoutOf(head)}`)].join(" ")}
          searchPlaceholder={t("shell.artifacts.search")}
          bulkActions={[
            {
              key: "unkeep",
              label: t("shell.artifacts.unkeep"),
              run: async (chosen) => {
                const done = await onEach(chosen, titleOf, (head) =>
                  assistantsApi.unkeepArtifact(head.id).catch((error: unknown) => {
                    // The server refuses while others read it, and once the discussion is gone: said in the person's language.
                    const code = error instanceof ApiError ? error.problem.code : undefined;
                    if (code === "shared") throw new Error(t("shell.artifacts.unkeepShared"));
                    if (code === "discussion_gone") throw new Error(t("shell.artifacts.unkeepRefused"));
                    if (code === "from_a_work_item") throw new Error(t("shell.artifacts.unkeepTicket"));
                    throw error;
                  }),
                );
                setOutcome(done);
                await refresh();
              },
            },
            {
              key: "erase",
              label: t("shell.artifacts.erase"),
              tone: "danger",
              confirm: (chosen) =>
                chosen.length === 1
                  ? t("shell.artifacts.eraseQuestion", { name: titleOf(chosen[0]!) })
                  : t("shell.artifacts.eraseManyQuestion", { n: chosen.length }),
              confirmLabel: (chosen) =>
                chosen.length === 1 ? t("shell.artifacts.eraseConfirm", { name: titleOf(chosen[0]!) }) : t("shell.artifacts.eraseMany", { n: chosen.length }),
              run: async (chosen) => {
                const done = await onEach(chosen, titleOf, (head) => assistantsApi.deleteArtifact(head.id));
                setOutcome(done);
                await refresh();
              },
            },
          ]}
          caption={t("shell.artifacts.kept")}
          testId="kept-artifacts"
          rowTestId={(head) => `artifact-${head.id}`}
          empty={
            <>
              <strong className="block">{t("shell.artifacts.none")}</strong>
              {t("shell.artifacts.noneHint")}{" "}
              <Link href="/ask" className={buttonClasses("secondary", "sm", "mt-3")}>
                {t("shell.artifacts.goToAsk")}
              </Link>
            </>
          }
          more={{ hasMore: Boolean(kept.hasNextPage), loading: kept.isFetchingNextPage, load: () => kept.fetchNextPage() }}
        />
      )}
    </section>
  );
}

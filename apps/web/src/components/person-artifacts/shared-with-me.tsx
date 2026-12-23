// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { formatOf, layoutOf, shownOf } from "@/components/ask/artifact-cards";
import { MY_ARTIFACTS_KEY } from "@/components/ask/artifact-keys";
import { DataTable, type DataColumn } from "@/components/data-table";
import { iconOf } from "@/components/file-viewer";
import { Badge, ErrorNote, ReadState } from "@/components/ui";
import { assistantsApi, ownerName, type SharedArtifact } from "@/lib/assistants-api";
import { relative, shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";

/** The page of the list the server gives at a time (ADR 0206). */
const PAGE = 50;

/** Where an artifact is read on a page of its own: its owner's viewer, or a reader's view of its published version. */
export const artifactHref = (id: string) => `/artifacts/${encodeURIComponent(id)}`;

/**
 * When the version a reader reads was made, which is how old what it shows is, whenever it was published
 * (S108-05, ADR 0356 §6): the date, with its age when it was made on a day before its publication.
 */
export function madeWhen(made: string, published: string | null | undefined): string {
  const earlier = Boolean(published) && new Date(made).toDateString() !== new Date(published as string).toDateString();
  return earlier ? `${shortDate(made)} (${relative(made)})` : shortDate(made);
}

/**
 * What others shared with the person (S95-07, ADR 0295 §7 to §9), the last published first: each with who shared
 * it, its layout, when its version was made and published and whether that version is restricted. A row opens the
 * artifact's own page, where the reader's view is. Nothing is decided here: a reader keeps, shares and erases
 * nothing.
 */
export function SharedWithMe() {
  const { t } = useMessages();
  const shared = useInfiniteQuery({
    queryKey: [...MY_ARTIFACTS_KEY, "shared"],
    queryFn: ({ pageParam }) => assistantsApi.sharedArtifacts({ cursor: pageParam, limit: PAGE }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  const rows = shared.data?.pages.flatMap((page) => page.items) ?? [];
  const columns: DataColumn<SharedArtifact>[] = [
    {
      key: "title",
      header: t("shell.artifacts.col.title"),
      cell: (artifact) => {
        const Icon = iconOf(shownOf({ title: artifact.title, name: artifact.title }, formatOf(artifact)));
        return (
          <span className="flex flex-wrap items-center gap-2">
            <Icon aria-hidden className="size-4 shrink-0 text-ink-muted" strokeWidth={1.75} />
            <span className="min-w-0 truncate" data-verbatim>
              {artifact.title}
            </span>
            {artifact.restricted && (
              <Badge tone="warn" title={t("ask.artifactRestrictedWhy")}>
                {t("ask.artifactRestricted")}
              </Badge>
            )}
          </span>
        );
      },
      sortValue: (artifact) => artifact.title,
    },
    {
      key: "owner",
      header: t("shell.artifacts.col.owner"),
      cell: (artifact) => {
        const owner = ownerName(artifact.owner);
        // A name is data and keeps its case; the words said in its place are the console's.
        return owner ? <span data-verbatim>{owner}</span> : t("shell.artifacts.someone");
      },
      sortValue: (artifact) => ownerName(artifact.owner) ?? t("shell.artifacts.someone"),
    },
    {
      key: "layout",
      header: t("shell.artifacts.col.layout"),
      cell: (artifact) => t(`ask.artifactLayout.${layoutOf(artifact)}`),
      sortValue: (artifact) => t(`ask.artifactLayout.${layoutOf(artifact)}`),
    },
    {
      key: "made",
      header: t("shell.artifacts.col.made"),
      className: "text-xs",
      cell: (artifact) => (artifact.made_at ? madeWhen(artifact.made_at, artifact.published_at) : "—"),
      sortValue: (artifact) => artifact.made_at ?? "",
    },
    {
      key: "published",
      header: t("shell.artifacts.col.published"),
      className: "text-xs",
      cell: (artifact) => (artifact.published_at ? shortDate(artifact.published_at) : "—"),
      sortValue: (artifact) => artifact.published_at ?? "",
    },
  ];
  return (
    <section className="space-y-3" aria-label={t("shell.artifacts.shared")}>
      {shared.error ? (
        <ErrorNote>{String(shared.error)}</ErrorNote>
      ) : !shared.data ? (
        <ReadState lecture={shared} quoi={t("shell.artifacts.sharedRead")} />
      ) : (
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(artifact) => artifact.id}
          rowHref={(artifact) => artifactHref(artifact.id)}
          searchText={(artifact) => [artifact.title, ownerName(artifact.owner) ?? t("shell.artifacts.someone"), t(`ask.artifactLayout.${layoutOf(artifact)}`)].join(" ")}
          searchPlaceholder={t("shell.artifacts.sharedSearch")}
          caption={t("shell.artifacts.shared")}
          testId="shared-artifacts"
          rowTestId={(artifact) => `shared-${artifact.id}`}
          empty={
            <>
              <strong className="block">{t("shell.artifacts.sharedNone")}</strong>
              {t("shell.artifacts.sharedNoneHint")}
            </>
          }
          more={{ hasMore: Boolean(shared.hasNextPage), loading: shared.isFetchingNextPage, load: () => shared.fetchNextPage() }}
        />
      )}
    </section>
  );
}

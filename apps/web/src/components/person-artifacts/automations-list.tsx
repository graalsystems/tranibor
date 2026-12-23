// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { MY_ARTIFACTS_KEY } from "@/components/ask/artifact-keys";
import { DataTable, type DataColumn } from "@/components/data-table";
import { buttonClasses, ErrorNote, ReadState } from "@/components/ui";
import { assistantsApi, type ArtifactHead } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import { describeSchedule } from "@/lib/schedule";
import { attentionWords, lastRunWords, nextRunWords, type Scheduled } from "./automation-words";
import { artifactHref } from "./shared-with-me";

/** The page of the list the server gives at a time (ADR 0206). */
const PAGE = 50;

type Automation = ArtifactHead & { schedule: Scheduled };

/**
 * The person's scheduled automations (S108-04, ADR 0356 §5), in any state: when each runs, how its last run ended
 * and what it asks of them. A row opens the artifact's page, where everything is done; nothing is decided here.
 */
export function AutomationsList() {
  const messages = useMessages();
  const { t, locale } = messages;
  const list = useInfiniteQuery({
    queryKey: [...MY_ARTIFACTS_KEY, "automations"],
    queryFn: ({ pageParam }) => assistantsApi.myArtifacts({ scheduled: true, cursor: pageParam, limit: PAGE }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  const rows = (list.data?.pages.flatMap((page) => page.items) ?? []).filter((head): head is Automation => Boolean(head.schedule));
  const name = (head: Automation) => head.title || head.name;
  const when = (head: Automation) => describeSchedule(head.schedule.cron, head.schedule.timezone, locale).sentence;
  const columns: DataColumn<Automation>[] = [
    {
      key: "name",
      header: t("shell.artifacts.col.title"),
      cell: (head) => (
        <span className="font-medium text-ink" data-verbatim>
          {name(head)}
        </span>
      ),
      sortValue: name,
    },
    { key: "when", header: t("shell.automations.col.when"), cell: when, sortValue: when },
    {
      key: "next",
      header: t("shell.automations.col.next"),
      className: "text-xs",
      cell: (head) => nextRunWords(messages, head.schedule),
      sortValue: (head) => head.schedule.next_run_at ?? "",
    },
    {
      key: "last",
      header: t("shell.automations.col.last"),
      className: "text-xs",
      cell: (head) => lastRunWords(messages, head.schedule),
      sortValue: (head) => lastRunWords(messages, head.schedule),
    },
    {
      key: "attention",
      header: t("shell.automations.col.attention"),
      className: "text-xs",
      cell: (head) => attentionWords(messages, head.schedule) ?? <span className="text-ink-muted">{t("shell.automations.nothing")}</span>,
      sortValue: (head) => attentionWords(messages, head.schedule) ?? "",
    },
  ];
  return (
    <section className="space-y-3" aria-label={t("shell.automations.label")}>
      {list.error ? (
        <ErrorNote>{String(list.error)}</ErrorNote>
      ) : !list.data ? (
        <ReadState lecture={list} quoi={t("shell.automations.read")} />
      ) : (
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(head) => head.id}
          rowHref={(head) => artifactHref(head.id)}
          searchText={(head) => [name(head), head.name].join(" ")}
          searchPlaceholder={t("shell.automations.search")}
          caption={t("shell.automations.label")}
          testId="automations"
          rowTestId={(head) => `automation-${head.id}`}
          empty={
            <>
              <strong className="block">{t("shell.automations.none")}</strong>
              {t("shell.automations.noneHint")}{" "}
              <Link href="/ask" className={buttonClasses("secondary", "sm", "mt-3")}>
                {t("shell.artifacts.goToAsk")}
              </Link>
            </>
          }
          more={{ hasMore: Boolean(list.hasNextPage), loading: list.isFetchingNextPage, load: () => list.fetchNextPage() }}
        />
      )}
    </section>
  );
}

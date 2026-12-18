// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { use, useState } from "react";
import { LiveIndicator, useActivityFeed } from "@/components/live/live-kit";
import { LiveBoardSection } from "@/components/workflows/live-board-section";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import {
  type Currency,
  monthStart,
  orgCurrency,
  reportRate,
} from "@/lib/spend";
import {
  Button,
  buttonClasses,
  Drawer,
  Empty,
  ErrorNote,
} from "@/components/ui";
import { WorkflowChip } from "@/components/workflow-chip";
import { rich } from "@/components/project/rich";
import { cn } from "@/lib/cn";
import { workflowHueClasses } from "@/lib/workflow-hue";
import {
  boardWorkflows,
  columnsFromGraph,
  itemsOf,
  nextToDo,
  visibleColumns,
  waitsForAPerson,
} from "@/components/workflows/board";
import { NextBand } from "@/components/workflows/next-band";
import { type BoardSectionModel } from "@/components/workflows/board-section";
import { NewWorkItemForm } from "@/components/workflows/new-work-item";
import { useShowEmptyColumns } from "@/components/workflows/show-empty-columns";
import { api, IS_MOCK, WORK_ITEMS_CAP } from "@/lib/api";
import { type Holder, holderOf } from "@/lib/holder";
import { trackerOf } from "@/lib/tracker";
import type { WorkItemDto } from "@/lib/types";

const NO_ITEMS: WorkItemDto[] = [];

/**
 * The project's board (ADR 0031, S16-10): one section per workflow, the default first, each with the
 * workflow's states as columns (read by the validator) and the tickets pinned to it. A project with
 * several workflows showed only the default one, and its other tickets looked lost (FON-270,
 * 2026-11-02). `?workflow=` narrows the page to one workflow and keeps the choice in the URL.
 * The page takes the whole width, and empty columns stay out of the way unless asked for.
 */
export default function BoardPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const queryClient = useQueryClient();
  const pathname = usePathname();
  const search = useSearchParams();
  // Whose work items (ADR 0247 §11): all of them, the caller's own, or the ones nobody holds. The API filters:
  // the board never answers "Mine" from the rows it happens to have read.
  const holder = holderOf(search.get("holder"));
  const items = useQuery({
    queryKey: ["items", slug, holder],
    queryFn: () =>
      api.allWorkItems(
        slug,
        undefined,
        holder === "all"
          ? undefined
          : { responsible: holder === "mine" ? "me" : "none" },
      ),
  });
  // What waits for the reader, in every workflow (ADR 0308 §5): the decision route's own rule, as the inbox
  // reads it, and the same query key, so one read serves both.
  const pending = useQuery({
    queryKey: ["me-pending"],
    queryFn: () => api.myPending(),
    staleTime: 30_000,
  });
  const workflows = useQuery({
    queryKey: ["workflows", slug],
    queryFn: () => api.workflows(slug),
  });
  const defaultWorkflow =
    workflows.data?.find((w) => w.is_default)?.name ??
    workflows.data?.[0]?.name ??
    "";
  const chosen = search.get("workflow");
  const shown = boardWorkflows(workflows.data ?? [], chosen);
  // The same query keys as `useWorkflow`: a definition read here is not read again on its pages.
  const definitions = useQueries({
    queries: shown.map((w) => ({
      queryKey: ["workflow", slug, w.name],
      queryFn: () => api.workflowNamed(slug, w.name),
    })),
  });
  const validations = useQueries({
    queries: shown.map((w, index) => {
      const definition = definitions[index]?.data;
      return {
        queryKey: ["workflow-validation", slug, w.name, definition?.version],
        queryFn: () => api.validateWorkflow(definition?.yaml ?? ""),
        enabled: Boolean(definition?.yaml),
      };
    }),
  });
  // The board is live (ADR 0187 §4): one activity stream for the project, read by each workflow's section.
  const { org, orgs, chargement } = useSession();
  const { t } = useMessages();
  const currency: Currency = orgCurrency(orgs, org);
  const feed = useActivityFeed({
    org: chargement ? null : org,
    slug,
    demo: IS_MOCK,
  });
  const today = new Date().toISOString().slice(0, 10);
  // What the ledger says for this month: today's spend, and its rate to the organisation's currency.
  const spendReport = useQuery({
    queryKey: ["live-spend", slug, today],
    queryFn: () => api.costs(slug, "day", { since: monthStart(new Date()) }),
    refetchInterval: 60_000,
  });
  const spentToday =
    spendReport.data?.rows.find((r) => r.key === today)?.cost_usd ??
    (spendReport.data ? 0 : null);
  const usdTo = spendReport.data ? reportRate(spendReport.data) : null;
  const [showEmpty, setShowEmpty] = useShowEmptyColumns();
  const connectors = useQuery({
    queryKey: ["connectors", slug],
    queryFn: () => api.connectors(slug),
  });
  // A work item is filed from here whatever the tracker: with an external one the platform creates
  // the issue there first (ADR 0059).
  const tracker = trackerOf(connectors.data);
  const [nouvelle, setNouvelle] = useState(false);
  const [created, setCreated] = useState<WorkItemDto | null>(null);

  if (items.error)
    return <ErrorNote>{(items.error as Error).message}</ErrorNote>;

  const sections: BoardSectionModel[] = shown.map((w, index) => {
    const all = columnsFromGraph(
      validations[index]?.data?.graph ?? undefined,
      itemsOf(items.data?.items ?? [], w.name, w.name === defaultWorkflow),
    );
    const { shown: columns, hidden } = visibleColumns(all, showEmpty);
    const tickets = all.flatMap((column) => column.items);
    return {
      name: w.name,
      version: definitions[index]?.data?.version ?? w.version,
      description: w.description,
      isDefault: w.is_default,
      columns,
      hidden,
      total: tickets.length,
      waiting: tickets.filter(waitsForAPerson).length,
      paused: tickets.filter((item) => item.paused).length,
    };
  });
  const hiddenColumns = sections.reduce(
    (sum, section) => sum + section.hidden,
    0,
  );
  // What waits for a person, and where: a column can still be out of sight, and the only card with an
  // "approve" button used to sit there without a hint (second pass of 08/10, S23-09).
  const waiting = sections
    .flatMap((section) =>
      section.columns.flatMap((column) =>
        column.items
          .filter(waitsForAPerson)
          .map((item) => ({ item, column, workflow: section.name })),
      ),
    )
    // The one that has waited longest first.
    .sort((a, b) => askedAt(a.item) - askedAt(b.item));
  // Across every workflow of the project, whatever `?workflow=` narrows the sections to.
  const next = nextToDo(
    items.data?.items ?? NO_ITEMS,
    pending.data?.items ?? [],
    slug,
    chargement ? null : org,
  );
  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["items", slug] }),
      queryClient.invalidateQueries({ queryKey: ["me-pending"] }),
    ]);

  return (
    // `data-full-width`: the main container lets this page use the whole window (app/layout.tsx).
    <div className="space-y-4" data-full-width>
      <div className="flex flex-wrap items-center gap-3">
        {workflows.data && workflows.data.length > 0 && (
          <WorkflowSwitcher
            pathname={pathname}
            chosen={chosen}
            workflows={[...workflows.data].sort(
              (a, b) => Number(b.is_default) - Number(a.is_default),
            )}
          />
        )}
        <HolderSwitcher pathname={pathname} chosen={holder} workflow={chosen} />
        {(hiddenColumns > 0 || showEmpty) && (
          <Button
            size="sm"
            aria-pressed={showEmpty}
            onClick={() => setShowEmpty(!showEmpty)}
          >
            {showEmpty
              ? t("board.hideEmpty")
              : t("board.showEmpty", { count: hiddenColumns })}
          </Button>
        )}
        <span className="ml-auto flex items-center gap-3">
          <LiveIndicator connection={feed.connection} wall={false} />
          {/* The same work items as a list, searchable and sortable (OR-1204A-project-items). */}
          <Link
            href={`/p/${encodeURIComponent(slug)}/items`}
            className={buttonClasses("secondary", "sm")}
          >
            {t("project.items.list")}
          </Link>
          <Button tone="accent" size="sm" onClick={() => setNouvelle(true)}>
            {t("board.newWorkItem")}
          </Button>
        </span>
      </div>
      <Drawer
        open={nouvelle}
        onClose={() => setNouvelle(false)}
        title={t("board.newWorkItem")}
      >
        {nouvelle && (
          <NewWorkItemForm
            slug={slug}
            workflows={workflows.data?.map((w) => w.name) ?? []}
            initial={chosen ?? defaultWorkflow}
            tracker={tracker}
            onDone={(item) => {
              setNouvelle(false);
              setCreated(item);
              void refresh();
            }}
          />
        )}
      </Drawer>
      {created && (
        <p role="status" className="text-sm" data-testid="work-item-created">
          {rich(t("project.board.created"), {
            key: <span className="font-mono">{created.tracker_key}</span>,
            here: (
              <Link href={`/p/${slug}/items/${created.id}`}>
                {t("project.board.openHere")}
              </Link>
            ),
          })}
          {created.url && (
            <>
              {" · "}
              <a href={created.url} target="_blank" rel="noreferrer">
                {t("project.board.openIssue")}
              </a>
            </>
          )}
        </p>
      )}
      {items.isLoading && <Empty>{t("board.loading")}</Empty>}
      {items.data?.meta.has_more && (
        // Never a silent cut (S55-03): the board read the most recent tickets and says so.
        <p
          role="status"
          className="border border-info-line bg-info-soft px-3 py-2 text-sm text-info-text"
          data-testid="board-truncated"
        >
          {t("project.board.truncated", {
            count: items.data.items.length.toLocaleString("en"),
            cap: WORK_ITEMS_CAP.toLocaleString("en"),
          })}
        </p>
      )}
      {items.data && (pending.data || pending.error) && (
        <NextBand slug={slug} next={next} pendingError={Boolean(pending.error)} />
      )}
      {waiting.length > 0 && (
        <div
          className="raised border border-line border-l-2 border-l-waiting p-3 text-sm"
          data-testid="board-waiting"
        >
          <p className="font-medium">
            {waiting.length > 1
              ? t("board.waitingMany", { count: waiting.length })
              : t("board.waitingOne")}
          </p>
          <ul className="mt-1 space-y-1">
            {waiting.map(({ item, column, workflow }) => (
              <li key={item.id}>
                <a href={`#carte-${item.id}`}>{item.title}</a>
                <span className="text-ink-muted">
                  {t("board.inColumn", { column: column.display })}
                </span>
                {sections.length > 1 && (
                  <WorkflowChip name={workflow} className="ml-2 align-middle" />
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {chosen && workflows.data && sections.length === 0 && (
        <Empty>
          {rich(t("project.board.noWorkflow"), {
            name: <span className="font-mono">{chosen}</span>,
            all: <Link href={pathname}>{t("project.board.seeAll")}</Link>,
          })}
        </Empty>
      )}
      {sections.map((section, index) => (
        <LiveBoardSection
          // A new version of the workflow starts a new flow.
          key={`${section.name}|${section.version ?? ""}`}
          slug={slug}
          model={section}
          graph={validations[index]?.data?.graph ?? undefined}
          items={items.data?.items ?? NO_ITEMS}
          isDefault={shown[index]?.name === defaultWorkflow}
          showEmpty={showEmpty}
          feed={feed}
          // The demo plays its story once, on the default workflow.
          demo={IS_MOCK && shown[index]?.name === defaultWorkflow}
          alone={sections.length === 1}
          onDecided={refresh}
          currency={currency}
          usdTo={usdTo}
          spentTodayUsd={spentToday}
        />
      ))}
    </div>
  );
}

const askedAt = (item: WorkItemDto): number =>
  Date.parse(item.pending_request?.requested_at ?? "") || 0;

const HOLDER_LABEL = {
  all: "workflow.responsible.board.all",
  mine: "workflow.responsible.board.mine",
  unheld: "workflow.responsible.board.unheld",
} as const;

/** All, Mine and Unheld (ADR 0247 §11): links, so that the choice is in the URL and survives a reload. */
function HolderSwitcher({
  pathname,
  chosen,
  workflow,
}: {
  pathname: string;
  chosen: Holder;
  workflow: string | null;
}) {
  const { t } = useMessages();
  const href = (holder: Holder) => {
    const params = new URLSearchParams();
    if (workflow) params.set("workflow", workflow);
    if (holder !== "all") params.set("holder", holder);
    const text = params.toString();
    return text ? `${pathname}?${text}` : pathname;
  };
  return (
    <nav
      aria-label={t("workflow.responsible.board.filter")}
      className="flex items-center gap-1.5"
      data-testid="holder-switcher"
    >
      {(["all", "mine", "unheld"] as const).map((holder) => (
        <Link
          key={holder}
          href={href(holder)}
          aria-current={chosen === holder ? "page" : undefined}
          className={cn(
            "inline-flex items-center rounded-pill border px-3 py-1 text-sm no-underline whitespace-nowrap",
            chosen === holder
              ? "border-line-strong bg-surface-muted font-medium text-ink"
              : "border-line text-ink-muted hover:text-ink",
          )}
        >
          {t(HOLDER_LABEL[holder])}
        </Link>
      ))}
    </nav>
  );
}

/**
 * Which workflow the board shows (S55-03): every workflow of the project as a pill in its own colour,
 * always visible — even alone, the board says which workflow it is about. A link per workflow keeps
 * the choice in the URL (`?workflow=`).
 */
function WorkflowSwitcher({
  pathname,
  chosen,
  workflows,
}: {
  pathname: string;
  chosen: string | null;
  workflows: { name: string; is_default: boolean }[];
}) {
  const { t } = useMessages();
  const several = workflows.length > 1;
  const pill =
    "inline-flex items-center gap-1.5 rounded-pill border px-3 py-1 text-sm no-underline whitespace-nowrap";
  return (
    <nav
      aria-label={t("project.board.switcherLabel")}
      className="flex flex-wrap items-center gap-1.5"
    >
      {several && (
        <Link
          href={pathname}
          aria-current={!chosen ? "page" : undefined}
          className={cn(
            pill,
            !chosen
              ? "border-line-strong bg-surface-muted font-medium text-ink"
              : "border-line text-ink-muted hover:text-ink",
          )}
        >
          {t("project.board.allWorkflows")}
        </Link>
      )}
      {workflows.map((workflow) => {
        const hue = workflowHueClasses(workflow.name);
        const active = chosen === workflow.name || (!several && !chosen);
        return (
          <Link
            key={workflow.name}
            href={`${pathname}?workflow=${encodeURIComponent(workflow.name)}`}
            aria-current={active ? "page" : undefined}
            data-verbatim
            className={cn(
              pill,
              active
                ? cn(hue.pill, "font-medium")
                : "border-line text-ink-muted hover:text-ink",
            )}
          >
            <span
              aria-hidden
              className={cn("size-2 rounded-full", hue.solid)}
            />
            <span>{workflow.name}</span>
            {workflow.is_default && (
              <span className="text-xs">{t("project.board.default")}</span>
            )}
          </Link>
        );
      })}
    </nav>
  );
}

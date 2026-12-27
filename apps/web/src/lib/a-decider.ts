// SPDX-License-Identifier: Apache-2.0
/**
 * What waits for a person in the organisation (S23-02): the tickets stopped on a human request
 * (an approval, a question, a scope change, a task) and the governed actions waiting for approval
 * (ADR 0035).
 *
 * Before, `/approvals` showed only the actions: a ticket stopped on "Spec to approve" was only
 * visible by opening its project's board (review of 07/10, point 5: "no page tells me what is
 * waiting for me"). The inbox page reads the project tickets one project at a time, under the SAME keys
 * as the board (`["items", slug]`), so a decision taken here refreshes the board, and the other way round.
 * The menu's count, on every page, reads no ticket: `GET /me/pending` already lists the caller's requests.
 */
"use client";

import { useInfiniteQuery, useQueries, useQuery } from "@tanstack/react-query";
import { scopeOf } from "@/components/shell/navigation";
import { api, MY_PENDING_LIMIT } from "./api";
import { notArchived } from "./archived-projects";
import { tl, type MessageKey } from "./i18n";
import type {
  Action,
  BudgetAlert,
  EgressRule,
  HumanRequest,
  McpRequest,
  PendingItem,
  ProjectMemorySummary,
  WorkItemDto,
} from "./types";

export interface Waiting {
  item: WorkItemDto;
  request: HumanRequest;
  /** The due date has passed: the request will be chased, then escalated. */
  overdue: boolean;
  /** How many open work items wait for this one (their `blocked_by`, ADR 0308): deciding it unblocks them. */
  blocks?: number;
}

const LIBELLES: Record<string, MessageKey> = {
  approval: "lib.decider.kind.approval",
  scope_change: "lib.decider.kind.scopeChange",
  task: "lib.decider.kind.task",
};

/** A request's kind in words, in the rendered locale; any other (`question`, the same word in French) is said from its code. */
export function requestLabel(kind: string): string {
  const key = Object.hasOwn(LIBELLES, kind) ? LIBELLES[kind] : undefined;
  return key ? tl(key) : kind.replace(/_/g, " ");
}

/** Whom a request is addressed to, in words (ADR 0153): a person, a group, or the person first. */
export function addressedTo(request: Pick<HumanRequest, "assignee">): string {
  const who = request.assignee;
  if (who?.user && who.group) return tl("lib.decider.userThenGroup", { user: who.user, group: who.group });
  if (who?.user) return who.user;
  if (who?.group) return tl("lib.decider.group", { group: who.group });
  return tl("lib.decider.anyone");
}

/** What the request says about itself: its question, its summary, otherwise its kind. */
export function requestSummary(request: HumanRequest): string {
  const payload = request.payload ?? {};
  for (const key of ["question", "summary", "title", "instructions"]) {
    const value = payload[key];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return requestLabel(request.kind);
}

/**
 * The tickets that wait for someone, in the order to handle them: what is overdue first, then what holds the
 * most open work items back (they list it in `blocked_by`, ADR 0308), then the nearest due date, then what has
 * waited the longest. A request already decided waits for no one.
 */
export function waitingTickets(items: WorkItemDto[], now: number = Date.now()): Waiting[] {
  const dueTime = (a: Waiting) => (a.request.due_at ? new Date(a.request.due_at).getTime() : Infinity);
  // Among the items read: a project's board reads them all, up to its cap (S55-03).
  const held = new Map<string, number>();
  for (const item of items) {
    if (item.closed_at) continue;
    for (const blocker of item.blocked_by ?? []) {
      if (!blocker.closed) held.set(blocker.id, (held.get(blocker.id) ?? 0) + 1);
    }
  }
  return items
    .filter((item) => item.pending_request && !item.pending_request.decided_at)
    .map((item) => {
      const request = item.pending_request as HumanRequest;
      return {
        item,
        request,
        overdue: !!request.due_at && new Date(request.due_at).getTime() < now,
        blocks: held.get(item.id) ?? 0,
      };
    })
    .sort(
      (a, b) =>
        Number(b.overdue) - Number(a.overdue) ||
        (b.blocks ?? 0) - (a.blocks ?? 0) ||
        dueTime(a) - dueTime(b) ||
        new Date(a.request.requested_at).getTime() - new Date(b.request.requested_at).getTime(),
    );
}

/**
 * The waiting tickets split by whom they are addressed to (#2399): `mine` are the ones `GET /me/pending` lists
 * as the caller's own `human_step`s — the decision route's very rule, rank, group, person and SLA included,
 * and never an organisation administrator's override — and `others` the rest. A request is matched on its id
 * AND its work item's, so two tickets whose requests share an id are never confused.
 */
export function splitByAddressee(waiting: Waiting[], pending: PendingItem[]): { mine: Waiting[]; others: Waiting[] } {
  const own = new Set(
    pending.filter((p) => p.kind === "human_step").map((p) => `${p.where.work_item_id ?? ""}\u0000${p.id}`),
  );
  const mine: Waiting[] = [];
  const others: Waiting[] = [];
  for (const entry of waiting) {
    (own.has(`${entry.item.id}\u0000${entry.request.id}`) ? mine : others).push(entry);
  }
  return { mine, others };
}

/**
 * The actions that wait in ONE project (S39-04). Its budget alerts are not narrowed here: the API
 * filters them by `project` (ADR 0206), an agent's alert staying organisation-level as an agent serves
 * several projects. Pure, so it is tested without React Query.
 */
export function waitingInProject(actions: Action[], slug: string): Action[] {
  return actions.filter((action) => action.project_slug === slug);
}

/** How many budget alerts the inbox asks for at once; "More" asks the next page. */
const BUDGET_PAGE = 50;

/**
 * What members asked an administrator for, and the budgets that crossed a threshold: the inbox's reads that need
 * no ticket, so the administration's overview counts them without reading every project's board.
 */
export function useRequests(org: string, project?: string) {
  // A budget that crossed a threshold waits for a person to have seen it (S29-04).
  const budgets = useInfiniteQuery({
    queryKey: ["budget-alerts", org, project ?? null],
    queryFn: ({ pageParam }) => api.budgetAlerts(org, { project, cursor: pageParam, limit: BUDGET_PAGE }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => (last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined),
    staleTime: 30_000,
  });
  const budgetAlerts = budgets.data?.pages.flatMap((page) => page.items) ?? [];
  // Network access someone asked for (S39-22): organisation-level, so never in a project's inbox.
  const egress = useQuery({
    queryKey: ["egress", org],
    queryFn: () => api.orgEgress(org),
    staleTime: 30_000,
    enabled: !project,
  });
  // Servers members asked an administrator to install (ADR 0267): organisation-level, like network access. Read
  // apart: a deployment that does not serve them, or a read refused, leaves the rest of the inbox as it was.
  const mcp = useQuery({
    queryKey: ["mcp-requests", org],
    queryFn: () => api.mcpRequests(org, "all"),
    staleTime: 30_000,
    enabled: !project,
    retry: false,
  });
  const canDecideMcp = !project && !!mcp.data?.can_decide;
  const mcpRequests: McpRequest[] = canDecideMcp ? (mcp.data?.items ?? []).filter((r) => r.status === "requested") : [];
  const egressRequests: EgressRule[] = project ? [] : (egress.data?.requests ?? []);
  const canDecideEgress = !project && !!egress.data?.can_decide;
  return { budgets, budgetAlerts, egress, egressRequests, canDecideEgress, mcp, mcpRequests, canDecideMcp };
}

/**
 * The inbox's reads, shared by the page and the counters. With `project`,
 * only that project's tickets are read (same query key as its board), and the lists are narrowed.
 * `countOnly` reads no ticket: only `total` means something then.
 */
export function useADecider(org: string, project?: string, countOnly = false) {
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
    staleTime: 30_000,
    enabled: !project,
  });
  const slugs = project
    ? [project]
    : (projects.data?.items ?? []).filter(notArchived).map((project) => project.slug);
  const tickets = useQueries({
    queries: (countOnly ? [] : slugs).map((slug) => ({
      queryKey: ["items", slug],
      queryFn: () => api.allWorkItems(slug),
      staleTime: 30_000,
    })),
  });
  // What the decision route lets the caller answer themselves (#2399): the API's rule, not the page's guess.
  const mine = useQuery({
    queryKey: ["me-pending"],
    queryFn: () => api.myPending(),
    staleTime: 30_000,
    // No ticket read refreshes the count any more: a new request reaches it at this pace.
    refetchInterval: countOnly && 60_000,
  });
  const actions = useQuery({
    queryKey: ["org-actions", org, project ?? null],
    queryFn: () => api.pendingOrgActions(org, project),
    staleTime: 30_000,
  });
  const { budgets, budgetAlerts, egress, egressRequests, canDecideEgress, mcpRequests, canDecideMcp } = useRequests(org, project);
  // A project's memory loop whose last cycle failed (#2776): read from the database alone, cheap on every page.
  // Only for who can change that memory: a reader cannot act on it, so it is not in their inbox.
  const memory = useQuery({
    queryKey: ["memory-failures", org],
    queryFn: () => api.memoryIngestionFailures(org),
    staleTime: 60_000,
  });
  const memoryFailures: ProjectMemorySummary[] = (memory.data?.projects ?? []).filter(
    (row) => row.can_manage === true && (!project || row.project === project),
  );
  const read = tickets.flatMap((lecture) => lecture.data?.items ?? []);
  const waiting = waitingTickets(read);
  const addressed = splitByAddressee(waiting, mine.data?.items ?? []);
  const narrowedActions = project ? waitingInProject(actions.data?.items ?? [], project) : (actions.data?.items ?? []);
  return {
    /** The waiting tickets addressed to the caller: the only ones the inbox offers to decide. */
    tickets: addressed.mine,
    /** The waiting tickets addressed to someone else: listed behind a filter, never with a gesture. */
    othersTickets: addressed.others,
    /** What is addressed to the caller could not be read: no ticket is offered, and the page says why. */
    mineError: mine.error,
    /** `GET /me/pending` was cut at its limit: a ticket of the caller's may be listed as someone else's. */
    minePartial: (mine.data?.items.length ?? 0) >= MY_PENDING_LIMIT,
    actions: narrowedActions,
    budgets: budgetAlerts,
    /** More budget alerts wait on the server than the pages read so far. */
    budgetsHaveMore: !!budgets.hasNextPage,
    loadMoreBudgets: () => void budgets.fetchNextPage(),
    loadingMoreBudgets: budgets.isFetchingNextPage,
    /** The requests for network access that wait for an administrator (S39-22). */
    egressRequests,
    canDecideEgress,
    /** The MCP servers members asked for, for an administrator only (ADR 0267). */
    mcpRequests,
    canDecideMcp,
    /** The projects whose memory stopped learning: its last ingestion failed (#2776). */
    memoryFailures,
    /** The projects whose tickets could not be read: they are not counted, and we say so. */
    projetsIllisibles: slugs.filter((_, index) => tickets[index]?.error),
    /** More actions wait than the inbox reads: the count is a lower bound (ACTIONS_CAP). */
    moreActions: actions.data?.meta.has_more ?? false,
    erreur: projects.error ?? actions.error ?? budgets.error ?? egress.error ?? null,
    pret:
      (!!project || !!projects.data) &&
      tickets.every((lecture) => !lecture.isPending) &&
      // A list that could not be read is said in `erreur`, not waited for: one refused read used to
      // hold every panel of the inbox on "Reading…" (an instance in production, 2026-11-05).
      (!!actions.data || !!actions.error) &&
      (!!budgets.data || !!budgets.error) &&
      (!!project || !!egress.data || !!egress.error),
    /** The tickets are split only once what is addressed to the caller is read (or could not be). */
    ticketsReady: !!mine.data || !!mine.error,
    // Only those who can decide are told: a request someone else must answer is not their inbox.
    // Counting only, the very requests `splitByAddressee` would keep are read in `GET /me/pending`, by work item,
    // without those of an archived project.
    total:
      (countOnly
        ? new Set(
            mine.data?.items
              .filter(
                ({ kind, where: at }) =>
                  kind === "human_step" &&
                  at.org === org &&
                  (!project || at.project_slug === project) &&
                  !projects.data?.items.some((p) => p.status === "archived" && p.slug === at.project_slug),
              )
              .map((p) => p.where.work_item_id),
          ).size
        : addressed.mine.length) +
      narrowedActions.length +
      budgetAlerts.length +
      (canDecideEgress ? egressRequests.length : 0) +
      mcpRequests.length +
      memoryFailures.length,
  };
}

/** The inbox count of the scope the path is in: the project's inside a project, the organisation's elsewhere. */
export function useInboxCount(org: string, pathname: string): number {
  const scope = scopeOf(pathname);
  return useADecider(org, scope.kind === "project" ? scope.slug : undefined, true).total;
}

/** What a budget alert says, in a sentence: whose budget, how far, how much of how much. */
export function phraseDeBudget(alerte: Pick<BudgetAlert, "scope" | "subject" | "period" | "threshold" | "spent_usd" | "budget_usd">): string {
  const de = `${budgetOwner(alerte.scope)} ${alerte.subject}`;
  const budget = `${alerte.period === "month" ? "monthly" : "daily"} budget`;
  const franchi = alerte.threshold >= 100 ? `has spent its whole ${budget}` : `has spent ${alerte.threshold} % of its ${budget}`;
  return `${de} ${franchi}: $${alerte.spent_usd.toFixed(2)} of $${alerte.budget_usd.toFixed(2)} ${alerte.period === "month" ? "this month" : "today"}.`;
}

/** Whose budget an alert is about. */
export function budgetOwner(scope: string): string {
  if (scope === "agent") return "Agent";
  return scope === "installation" ? "Assistant" : "Project";
}

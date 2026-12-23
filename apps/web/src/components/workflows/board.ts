// SPDX-License-Identifier: Apache-2.0
import { kindOfOutcome } from "@/components/ui";
import type { PendingItem, WorkflowGraph, WorkItemDto } from "@/lib/types";

export interface Column {
  state: string;
  display: string;
  /** The kind the workflow declares; absent, the badge deduces it from the state's name. */
  kind?: string;
  /** A terminal state, whatever its outcome: a declined column folds like a successful one. */
  terminal?: boolean;
  items: WorkItemDto[];
  /** The state is not in this workflow (migrated, old work item): the column says so (S23-04). */
  horsWorkflow?: boolean;
  /** The column of the work items stopped outside a terminal state: it is no state of the workflow. */
  stopped?: boolean;
}

/** The id of the column of stopped work items: no workflow state can hold a `:`. */
export const STOPPED_COLUMN = "platform:stopped";

/**
 * A board's columns: the workflow's states, in its order, as the VALIDATOR reads them (the
 * orchestrator's code). A regex on the YAML used to read them: a YAML indented by four spaces, or
 * written as a block, gave zero columns (ADR 0031, S16-10). A work item in a state the workflow
 * does not know (migrated, old) stays visible, in a column of its own. A work item that ended outside a
 * terminal state (stopped, ADR 0308 §6) keeps that state's name: it leaves its column for a last one, or it
 * reads as still to do. An imported demonstration ticket (ADR 0216) reads as it was written.
 */
export function columnsFromGraph(graph: WorkflowGraph | undefined, items: WorkItemDto[]): Column[] {
  const declared = (graph?.nodes ?? []).map((node) => ({
    state: node.id,
    display: node.display,
    kind: node.terminal ? kindOfOutcome(node.outcome) : node.kind === "wait" ? "wait" : undefined,
    terminal: Boolean(node.terminal),
  }));
  const byState = new Map<string, WorkItemDto[]>();
  // Only a state the graph declares and does not end in: without a graph (loading, refused) or for a state
  // the workflow no longer declares, nothing says the ticket stopped, and a ticket delivered in a terminal
  // state since removed must not read as stopped. The server's outcome is checked too: it reads the
  // workflow the ticket was born in.
  const openStates = new Set(declared.filter((entry) => !entry.terminal).map((entry) => entry.state));
  const stopped: WorkItemDto[] = [];
  for (const item of inProjectOrder(items)) {
    const stoppedOutside =
      Boolean(item.closed_at) &&
      !item.imported &&
      openStates.has(item.state) &&
      item.state_outcome !== "success" &&
      item.state_outcome !== "declined";
    if (stoppedOutside) stopped.push(item);
    else byState.set(item.state, [...(byState.get(item.state) ?? []), item]);
  }
  const columns: Column[] = declared.map((entry) => ({ ...entry, items: byState.get(entry.state) ?? [] }));
  for (const [state, stateItems] of byState) {
    if (!columns.some((column) => column.state === state)) {
      columns.push({ state, display: stateItems[0]?.state_display ?? state, items: stateItems, horsWorkflow: true });
    }
  }
  if (stopped.length > 0) {
    // Its heading is the reader's language, said where the column is drawn.
    columns.push({
      state: STOPPED_COLUMN,
      display: "",
      kind: kindOfOutcome("cancelled"),
      terminal: true,
      items: stopped,
      stopped: true,
    });
  }
  return columns;
}

/** The number a tracker key ends with (`PROJ-12` → 12); `null` for a key without one. */
export function keyNumber(key: string | null | undefined): number | null {
  const match = /(\d+)\s*$/.exec(key ?? "");
  return match ? Number(match[1]) : null;
}

/**
 * A column in the project's order (ADR 0308 §4): the moving tickets first, then the paused ones (what moves
 * is read first); within each, by the key's number, ascending, then by creation. The API lists the newest
 * first, so a project filed in order read upside down: its last work item sat above its first one. A key
 * without a number comes after the numbered ones, by its text.
 */
export function inProjectOrder(items: readonly WorkItemDto[]): WorkItemDto[] {
  return [...items].sort(
    (a, b) =>
      Number(a.paused ?? false) - Number(b.paused ?? false) ||
      byKeyNumber(a, b) ||
      (Date.parse(a.created_at ?? "") || 0) - (Date.parse(b.created_at ?? "") || 0),
  );
}

function byKeyNumber(a: WorkItemDto, b: WorkItemDto): number {
  const left = keyNumber(a.tracker_key);
  const right = keyNumber(b.tracker_key);
  if (left === null && right === null) return (a.tracker_key ?? "").localeCompare(b.tracker_key ?? "");
  if (left === null) return 1;
  if (right === null) return -1;
  return left - right;
}

/**
 * The columns a board shows: those holding a ticket, and the empty ones only on request. A workflow of
 * eight states with two tickets used to need a horizontal scroll to reach them (2026-11-02). A column
 * outside the workflow always holds a ticket, so it is always shown.
 */
export function visibleColumns(columns: Column[], showEmpty: boolean): { shown: Column[]; hidden: number } {
  const shown = showEmpty ? columns : columns.filter((column) => column.items.length > 0);
  return { shown, hidden: columns.length - shown.length };
}

/** How many tickets a terminal column lists before it folds the rest behind "Show all". */
export const TERMINAL_FOLD = 3;

/**
 * The tickets a column lists: all of them, except in a terminal column, which keeps its most recent
 * ones and folds the rest — a "Done" column grows forever and pushed the live ones out of sight.
 */
export function foldedItems(column: Column, expanded: boolean): { items: WorkItemDto[]; folded: number } {
  if (!(column.terminal || column.kind === "terminal") || expanded || column.items.length <= TERMINAL_FOLD) {
    return { items: column.items, folded: 0 };
  }
  const recent = [...column.items].sort((a, b) => recency(b) - recency(a)).slice(0, TERMINAL_FOLD);
  return { items: recent, folded: column.items.length - recent.length };
}

function recency(item: WorkItemDto): number {
  const when = item.closed_at ?? item.created_at;
  return when ? Date.parse(when) : 0;
}

/** Paused and still to resume: an ended ticket is not, whatever its flag says. */
export function isPaused(item: WorkItemDto): boolean {
  return Boolean(item.paused) && !item.closed_at;
}

/** A paused ticket waits for nobody: whatever it asked, nothing moves until it is resumed. */
export function waitsForAPerson(item: WorkItemDto): boolean {
  return Boolean(item.pending_request) && !item.paused && !item.closed_at;
}

/** Filed without being started (ADR 0201 §7): nothing runs until a person starts it. */
export function isNotStarted(item: WorkItemDto): boolean {
  return (
    item.temporal_wf_id === null && !item.paused && !item.closed_at && !item.imported && !item.redacted
  );
}

/** The work items it still waits for (ADR 0308 §1): its blockers not closed yet, in the project's order. */
export function openBlockers(item: WorkItemDto): NonNullable<WorkItemDto["blocked_by"]> {
  return (item.blocked_by ?? []).filter((blocker) => !blocker.closed);
}

/** Never started and waiting for nothing (ADR 0308 §3): the card offers to start it. */
export function isReadyToStart(item: WorkItemDto): boolean {
  return isNotStarted(item) && openBlockers(item).length === 0;
}

/**
 * Whether the card shows what the ticket cost (ADR 0308 §3): not before a first run — every card showed
 * "0.00 US$", one that never ran included. A run in flight, or a cost the ledger booked, shows it.
 */
export function showsCost(item: WorkItemDto): boolean {
  return (item.totals?.runs ?? 0) > 0 || (item.totals?.cost_usd ?? 0) > 0 || Boolean(item.current_run);
}

/** How many characters of a failure's message a card shows; the rest is one hover or focus away. */
export const FAILURE_LINE_MAX = 120;

/**
 * The sentence a failed card shows: the failure's message or summary, cut to `FAILURE_LINE_MAX`, or `null` when
 * there is none (the card then says "Failed"). Never the failure's kind (`workflow`, `policy_denied`): a code
 * is not a reason (2026-12-17).
 */
export function failureLine(message: string | null | undefined): { text: string; cut: boolean } | null {
  const text = (message ?? "").replace(/\s+/g, " ").trim();
  if (!text) return null;
  if (text.length <= FAILURE_LINE_MAX) return { text, cut: false };
  return { text: `${text.slice(0, FAILURE_LINE_MAX - 1).trimEnd()}…`, cut: true };
}

/** The workflows a board shows: all of them, the default first, or the one `?workflow=` names. */
export function boardWorkflows<T extends { name: string; is_default: boolean }>(
  workflows: T[],
  chosen: string | null,
): T[] {
  if (chosen) return workflows.filter((workflow) => workflow.name === chosen);
  return [...workflows].sort((a, b) => Number(b.is_default) - Number(a.is_default));
}

/** A workflow's work items: those pinned to it; a work item from before pinning goes to the default. */
export function itemsOf(items: WorkItemDto[], workflow: string, isDefault: boolean): WorkItemDto[] {
  return items.filter((item) => (item.workflow_name ? item.workflow_name === workflow : isDefault));
}

/** A request that waits for the reader (`GET /me/pending`'s `human_step`), on one of the project's work items. */
export interface NextRequest {
  id: string;
  workItemId: string;
  key: string | null;
  what: string;
  since: string;
  /** The workflow its work item is in, when the board read that work item. */
  workflow: string | null;
}

/** What the board's band lists (ADR 0308 §5). */
export interface NextToDo {
  requests: NextRequest[];
  ready: WorkItemDto[];
  failed: WorkItemDto[];
}

/** Its interpreter died and it is not closed: a person has to look at it. */
export function hasFailed(item: WorkItemDto): boolean {
  return Boolean(item.failure) && !item.closed_at && !item.redacted;
}

/**
 * What to do next on a project's board, for the person reading it (ADR 0308 §5): the human steps that wait for
 * them in every workflow of the project (the decision route's own rule, read from `GET /me/pending`), the
 * oldest first; the tickets ready to start, in the project's order (the first is where to start); and the failed
 * ones. `slug` may be qualified (`org:project`); an unqualified one is the session's organisation's.
 */
export function nextToDo(
  items: readonly WorkItemDto[],
  pending: readonly PendingItem[],
  slug: string,
  org: string | null,
): NextToDo {
  const workflowOf = new Map(items.map((item) => [item.id, item.workflow_name ?? null]));
  const [owner, project] = slug.includes(":") ? (slug.split(":", 2) as [string, string]) : [org, slug];
  const requests = pending
    .filter(
      (entry) =>
        entry.kind === "human_step" &&
        Boolean(entry.where.work_item_id) &&
        entry.where.project_slug === project &&
        (!owner || !entry.where.org || entry.where.org === owner),
    )
    .map((entry) => ({
      id: entry.id,
      workItemId: entry.where.work_item_id as string,
      key: entry.where.work_item_key ?? null,
      what: entry.what,
      since: entry.since,
      workflow: workflowOf.get(entry.where.work_item_id as string) ?? null,
    }))
    .sort((a, b) => (Date.parse(a.since) || 0) - (Date.parse(b.since) || 0));
  return {
    requests,
    ready: inProjectOrder(items.filter(isReadyToStart)),
    failed: inProjectOrder(items.filter(hasFailed)),
  };
}

/**
 * The workflows the reader's requests sit in, in the order they first appear, for the band's count line
 * ("1 request waits for you (review)"): a workflow's own counter counts that workflow alone, and a request of
 * another workflow read as a contradiction (2026-12-17). A request whose work item the board did not read adds none.
 */
export function requestWorkflows(requests: readonly NextRequest[]): string[] {
  return [...new Set(requests.flatMap((request) => (request.workflow ? [request.workflow] : [])))];
}

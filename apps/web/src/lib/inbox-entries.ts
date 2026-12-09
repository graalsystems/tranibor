// SPDX-License-Identifier: Apache-2.0
/**
 * The inbox as one list (the redesign of 2026-12-02): every thing that waits for a person — a ticket stopped on a human
 * request, a governed action, a host to open, an MCP server to install, a budget crossed — becomes one entry, classed by what is
 * expected of the person rather than by where it comes from. The page lists the entries on the left and
 * shows the selected one on the right; these functions are pure, so the classing and the filters are
 * tested without React.
 */
import type { Waiting } from "./a-decider";
import type { Action, BudgetAlert, EgressRule, McpRequest } from "./types";

/** What is expected of the person, in the order the filters show them. */
export const NEEDS = ["fix", "decide", "answer", "do", "acknowledge"] as const;
export type Need = (typeof NEEDS)[number];

/**
 * The reasons the orchestrator gives an approval it raises because a stage cannot start or finish on its
 * configuration (`refusals.py`, `_refusal_escalates`): approving does not unblock it, fixing the
 * configuration and replaying the stage does.
 */
const BLOCKED_REASONS = new Set(["configuration", "no_branch"]);

/** What a waiting ticket expects of the person. */
export function needOf(entry: Pick<Waiting, "request">): Need {
  const { kind, payload } = entry.request;
  if (kind === "task") return "do";
  if (kind === "question") return "answer";
  if (kind === "approval" && BLOCKED_REASONS.has(String(payload?.reason ?? "")))
    return "fix";
  return "decide";
}

export type InboxEntry =
  | {
      key: string;
      need: Need;
      kind: "ticket";
      waiting: Waiting;
      overdue: boolean;
    }
  | {
      key: string;
      need: "decide";
      kind: "action";
      action: Action;
      overdue: false;
    }
  | {
      key: string;
      need: "decide";
      kind: "egress";
      rule: EgressRule;
      overdue: false;
    }
  | {
      key: string;
      need: "decide";
      kind: "mcp";
      request: McpRequest;
      overdue: false;
    }
  | {
      key: string;
      need: "acknowledge";
      kind: "budget";
      alert: BudgetAlert;
      overdue: false;
    };

/**
 * The entries in the order to handle them: the tickets first, already sorted by `waitingTickets` (what is
 * overdue, then the nearest due date, then what has waited longest), then the actions, the hosts, the MCP
 * servers asked for (ADR 0267) and the budgets, which carry no due date, each in the order the API gave.
 */
export function inboxEntries(parts: {
  tickets: Waiting[];
  actions?: Action[];
  egress?: EgressRule[];
  mcp?: McpRequest[];
  budgets?: BudgetAlert[];
}): InboxEntry[] {
  return [
    ...parts.tickets.map(
      (waiting): InboxEntry => ({
        key: `ticket:${waiting.item.id}:${waiting.request.id}`,
        need: needOf(waiting),
        kind: "ticket",
        waiting,
        overdue: waiting.overdue,
      }),
    ),
    ...(parts.actions ?? []).map(
      (action): InboxEntry => ({
        key: `action:${action.id}`,
        need: "decide",
        kind: "action",
        action,
        overdue: false,
      }),
    ),
    ...(parts.egress ?? []).map(
      (rule): InboxEntry => ({
        key: `egress:${rule.id}`,
        need: "decide",
        kind: "egress",
        rule,
        overdue: false,
      }),
    ),
    ...(parts.mcp ?? []).map(
      (request): InboxEntry => ({
        key: `mcp:${request.id}`,
        need: "decide",
        kind: "mcp",
        request,
        overdue: false,
      }),
    ),
    ...(parts.budgets ?? []).map(
      (alert): InboxEntry => ({
        key: `budget:${alert.id}`,
        need: "acknowledge",
        kind: "budget",
        alert,
        overdue: false,
      }),
    ),
  ];
}

/** The words an entry is found by: its title, its project, its ticket key, its host, who proposed or asked for it. */
export function entryText(entry: InboxEntry): string {
  switch (entry.kind) {
    case "ticket": {
      const { item } = entry.waiting;
      return [item.title, item.project_slug, item.tracker_key].join(" ");
    }
    case "action":
      return [
        entry.action.title,
        entry.action.project_slug,
        String(entry.action.proposed_by?.id ?? ""),
      ].join(" ");
    case "egress":
      return [
        entry.rule.host,
        entry.rule.reason ?? "",
        entry.rule.requested_by ?? "",
      ].join(" ");
    case "mcp":
      return [
        entry.request.title,
        entry.request.reason ?? "",
        entry.request.requested_by,
      ].join(" ");
    case "budget":
      return [entry.alert.scope, entry.alert.subject].join(" ");
  }
}

/** The entries one need and a search keep; `all` keeps every need, an empty search every entry. */
export function filterEntries(
  entries: InboxEntry[],
  need: Need | "all",
  search: string,
): InboxEntry[] {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  return entries.filter((entry) => {
    if (need !== "all" && entry.need !== need) return false;
    const text = entryText(entry).toLowerCase();
    return words.every((word) => text.includes(word));
  });
}

/** How many entries wait for each need. */
export function countByNeed(entries: InboxEntry[]): Record<Need, number> {
  const counts = Object.fromEntries(NEEDS.map((need) => [need, 0])) as Record<
    Need,
    number
  >;
  for (const entry of entries) counts[entry.need] += 1;
  return counts;
}

/**
 * The entry to show: the one chosen if it is still listed; otherwise — it was just decided, or a filter
 * hid it — the one that took its place in the list, so deciding moves on to the next; the first one when
 * nothing was chosen yet. `undefined` only when the list is empty.
 */
export function selectedEntry(
  shown: InboxEntry[],
  chosen: { key: string; index: number } | null,
): InboxEntry | undefined {
  if (shown.length === 0) return undefined;
  if (!chosen) return shown[0];
  return (
    shown.find((entry) => entry.key === chosen.key) ??
    shown[Math.min(chosen.index, shown.length - 1)]
  );
}

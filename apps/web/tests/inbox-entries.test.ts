import { describe, expect, it } from "vitest";
import type { Waiting } from "@/lib/a-decider";
import {
  countByNeed,
  filterEntries,
  inboxEntries,
  needOf,
  selectedEntry,
} from "@/lib/inbox-entries";
import type { Action, BudgetAlert, EgressRule, McpRequest, WorkItemDto } from "@/lib/types";

const waiting = (
  id: string,
  kind: "approval" | "question" | "scope_change" | "task",
  payload: Record<string, unknown> = {},
  title = `Ticket ${id}`,
): Waiting => ({
  item: {
    id,
    project_slug: "billing-api",
    tracker_key: `acme/billing-api#${id}`,
    title,
    state: "waiting",
  } as WorkItemDto,
  request: {
    id: `r-${id}`,
    kind,
    payload,
    requested_at: "2026-11-05T09:40:00Z",
  },
  overdue: false,
});

const action = { id: "a1", origin: "tool", kind: "create_account", title: "Open a billing account", project_slug: "billing-api", status: "pending_approval", proposed_by: { kind: "agent", id: "agent:coordinator" } } as Action;
const rule = { id: "eg-1", host: "mcp.example.test", ports: [443], used_by: ["api"], status: "requested", requested_by: "lea@acme.dev" } as EgressRule;
const server = { id: "mr-1", title: "Notion", status: "requested", reason: "for the wiki", requested_by: "ana@acme.dev", requested_at: "2026-12-05T09:40:00Z" } as McpRequest;
const alert = { id: "b1", scope: "project", subject: "billing-api", period: "day", period_key: "2026-12-02", threshold: 80, spent_usd: 8, budget_usd: 10, status: "open" } as BudgetAlert;

describe("what a waiting ticket expects of the person (the inbox redesign of 2026-12-02)", () => {
  it("is to fix a stage blocked on its configuration, though the request is an approval", () => {
    // The two reasons `refusals.py` gives an approval it raises when a stage cannot start or finish.
    expect(needOf(waiting("w1", "approval", { reason: "configuration" }))).toBe("fix");
    expect(needOf(waiting("w2", "approval", { reason: "no_branch" }))).toBe("fix");
  });

  it("is to decide any other approval, a budget or stage cap included, and a scope change", () => {
    expect(needOf(waiting("w1", "approval"))).toBe("decide");
    expect(needOf(waiting("w2", "approval", { reason: "max_stages" }))).toBe("decide");
    expect(needOf(waiting("w3", "scope_change"))).toBe("decide");
  });

  it("is to answer a question and to do a task", () => {
    expect(needOf(waiting("w1", "question"))).toBe("answer");
    expect(needOf(waiting("w2", "task"))).toBe("do");
  });
});

describe("the inbox as one list", () => {
  const entries = inboxEntries({
    tickets: [waiting("w1", "task", {}, "Export invoices as PDF"), waiting("w2", "approval", { reason: "configuration" })],
    actions: [action],
    egress: [rule],
    mcp: [server],
    budgets: [alert],
  });

  it("puts the tickets first, in their order, then the actions, the hosts, the MCP servers and the budgets", () => {
    expect(entries.map((entry) => entry.key)).toEqual([
      "ticket:w1:r-w1",
      "ticket:w2:r-w2",
      "action:a1",
      "egress:eg-1",
      "mcp:mr-1",
      "budget:b1",
    ]);
    expect(countByNeed(entries)).toEqual({ fix: 1, decide: 3, answer: 0, do: 1, acknowledge: 1 });
  });

  it("keeps one need, and finds an entry by every word of a search, in any case", () => {
    expect(filterEntries(entries, "decide", "").map((entry) => entry.key)).toEqual(["action:a1", "egress:eg-1", "mcp:mr-1"]);
    expect(filterEntries(entries, "all", "wiki ana").map((entry) => entry.key)).toEqual(["mcp:mr-1"]);
    expect(filterEntries(entries, "all", "INVOICES pdf").map((entry) => entry.key)).toEqual(["ticket:w1:r-w1"]);
    expect(filterEntries(entries, "all", "billing-api#w2").map((entry) => entry.key)).toEqual(["ticket:w2:r-w2"]);
    expect(filterEntries(entries, "all", "coordinator").map((entry) => entry.key)).toEqual(["action:a1"]);
    expect(filterEntries(entries, "all", "lea@acme.dev").map((entry) => entry.key)).toEqual(["egress:eg-1"]);
    expect(filterEntries(entries, "do", "billing")).toHaveLength(1);
    expect(filterEntries(entries, "answer", "")).toEqual([]);
  });

  it("shows the chosen entry, then the one that took its place once it is decided, and the first by default", () => {
    expect(selectedEntry(entries, null)?.key).toBe("ticket:w1:r-w1");
    expect(selectedEntry(entries, { key: "action:a1", index: 2 })?.key).toBe("action:a1");
    const afterDecision = entries.filter((entry) => entry.key !== "action:a1");
    expect(selectedEntry(afterDecision, { key: "action:a1", index: 2 })?.key).toBe("egress:eg-1");
    const lastDecided = entries.filter((entry) => entry.key !== "budget:b1");
    expect(selectedEntry(lastDecided, { key: "budget:b1", index: 5 })?.key).toBe("mcp:mr-1");
    expect(selectedEntry([], { key: "budget:b1", index: 4 })).toBeUndefined();
  });
});

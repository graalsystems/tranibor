// SPDX-License-Identifier: Apache-2.0
/**
 * The demo's My space and Administration › Spaces (ADR 0348), so that the console runs beside the API that serves
 * them: a space that spent part of its month, three things that run in the person's name (one failing, one paused),
 * pause, resume and delete as the API answers them, the organisation's policy and two members' spaces as amounts.
 */
import { ApiError } from "@/lib/api";
import { pageOf } from "@/mocks/paging";
import type { CostReport, MySpace, OrgSpace, SpaceAutomation, SpacePolicy } from "@/lib/types";

const iso = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const ahead = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString();

let policy: SpacePolicy = {
  audience_groups: ["@members"],
  month_cap_usd: 50,
  run_cap_usd: null,
  network: { allow_domains: [], deny_domains: [] },
  memory_enabled: true,
  personal_runner_allowed: true,
  lent_subscription_allowed: true,
  search_query_reuse_allowed: false,
  run_retention_days: 90,
  discussion_retention_days: null,
  frozen_retention_days: 30,
};

const automations: SpaceAutomation[] = [
  {
    id: "recipe:a-expenses",
    kind: "recipe",
    title: "Expense lines",
    trigger: "Every Monday at 08:00",
    last_run: { at: iso(60 * 30), outcome: "succeeded", work_item_id: "w1" },
    next_run_at: ahead(60 * 24 * 3),
    month_spent_usd: 4.1,
    state: "active",
    state_detail: null,
    open_path: "/artifacts/a-expenses",
  },
  {
    id: "task:t-collections",
    kind: "task",
    title: "Collections digest",
    trigger: "Every weekday at 07:00",
    last_run: { at: iso(90), outcome: "failed", work_item_id: "w2" },
    next_run_at: ahead(60 * 20),
    month_spent_usd: 1.2,
    state: "failing",
    state_detail: "Its last two runs failed.",
    open_path: "/assistants/northwind/back-office?tab=tasks",
  },
  {
    id: "event_rule:r-teams",
    kind: "event_rule",
    title: "When a Teams message names me",
    trigger: "When a Teams message names me",
    last_run: null,
    next_run_at: null,
    month_spent_usd: 0,
    state: "paused",
    state_detail: null,
    open_path: "/me/event-rules",
  },
];

const spaces: OrgSpace[] = [
  {
    user: { id: "u-ann", display_name: "Ann Archer", email: "ann@northwind.test" },
    state: "active",
    month_spent_usd: 18.4,
    month_cap_usd: 50,
    automations_active: 2,
    last_activity_at: iso(30),
  },
  {
    user: { id: "u-bob", display_name: "Bob Baker", email: "bob@northwind.test" },
    state: "frozen",
    month_spent_usd: 0,
    month_cap_usd: 50,
    automations_active: 0,
    last_activity_at: iso(60 * 24 * 12),
  },
];

function mySpace(org: string): MySpace {
  return {
    id: "space-demo",
    org,
    created_at: iso(60 * 24 * 90),
    state: "active",
    month: { period: new Date().toISOString().slice(0, 7), spent_usd: 18.4, cap_usd: policy.month_cap_usd ?? null },
    counts: {
      discussions: 12,
      automations_active: automations.filter((a) => a.state === "active").length,
      runs_open: 1,
      waiting: 0,
    },
    policy: {
      may_spend: true,
      month_cap_usd: policy.month_cap_usd ?? null,
      run_cap_usd: policy.run_cap_usd ?? null,
      network: policy.network ?? {},
      memory_enabled: policy.memory_enabled ?? true,
      personal_runner_allowed: policy.personal_runner_allowed ?? true,
      lent_subscription_allowed: policy.lent_subscription_allowed ?? true,
      // The mock has no ceiling: the setting alone decides what the person is told.
      search_may_reuse_queries: policy.search_query_reuse_allowed ?? false,
      run_retention_days: policy.run_retention_days ?? 90,
      discussion_retention_days: policy.discussion_retention_days ?? null,
    },
  };
}

function costs(group: string): CostReport {
  const rows =
    group === "automation"
      ? [
          { key: "recipe:a-expenses", cost_usd: 4.1, cost_eur: 3.8 },
          { key: "task:t-collections", cost_usd: 1.2, cost_eur: 1.1 },
          { key: "—", cost_usd: 13.1, cost_eur: 12.1, subject_project: "billing-api" },
        ]
      : group === "assistant"
        ? [{ key: "northwind/back-office", cost_usd: 18.4, cost_eur: 17 }]
        : [
            { key: iso(60 * 24 * 2).slice(0, 10), cost_usd: 6.2, cost_eur: 5.7 },
            { key: iso(60 * 24).slice(0, 10), cost_usd: 12.2, cost_eur: 11.3 },
          ];
  return { group_by: group, rows, total: { cost_usd: 18.4, cost_eur: 17, budget_usd: policy.month_cap_usd ?? null } };
}

export function mySpaceApi(method: string, path: string, body: unknown): unknown {
  const [route = "", search = ""] = path.split("?");
  const query = new URLSearchParams(search);
  const base = /^\/orgs\/([^/]+)\/me\/space(\/.*)?$/.exec(route);
  if (base) {
    const below = base[2] ?? "";
    if (method === "GET" && below === "") return mySpace(decodeURIComponent(base[1]!));
    if (method === "GET" && below === "/automations") return pageOf(automations, query);
    if (method === "GET" && below === "/runs") return pageOf([], query);
    if (method === "GET" && below === "/costs") return costs(query.get("group_by") ?? "day");
    const gesture = /^\/automations\/([^/]+)(?:\/(pause|resume))?$/.exec(below);
    if (gesture) {
      const id = decodeURIComponent(gesture[1]!);
      const row = automations.find((a) => a.id === id);
      if (!row) throw new ApiError(404, { title: "Not Found", detail: "no such automation" });
      if (method === "DELETE" && !gesture[2]) {
        automations.splice(automations.indexOf(row), 1);
        return undefined;
      }
      if (method === "POST" && gesture[2]) {
        if (row.state === "stopped") {
          throw new ApiError(409, { title: "Conflict", detail: "it cannot fire any more", code: "automation_stopped" } as never);
        }
        row.state = gesture[2] === "pause" ? "paused" : "active";
        return structuredClone(row);
      }
    }
  }
  if (/^\/orgs\/[^/]+\/space-policy$/.test(route)) {
    if (method === "PUT") policy = { ...(body as SpacePolicy) };
    if (method === "GET" || method === "PUT") return structuredClone(policy);
  }
  if (method === "GET" && /^\/orgs\/[^/]+\/spaces$/.test(route)) {
    const q = (query.get("q") ?? "").toLowerCase();
    const state = query.get("state");
    return pageOf(
      spaces.filter(
        (s) =>
          (!q || s.user.email.toLowerCase().includes(q) || s.user.display_name.toLowerCase().includes(q)) &&
          (!state || s.state === state),
      ),
      query,
    );
  }
  return undefined;
}

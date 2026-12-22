// SPDX-License-Identifier: Apache-2.0
/**
 * The demo's code sessions (ADR 0344), so that the console runs beside the API that serves them: one on the
 * organisation's key that spent something, one on a person's own subscription whose spend nobody can read
 * (`spent_usd: null`, shown "—"), and one an administrator revoked. Revoking an open one answers the session
 * revoked; revoking it again answers 409 `code_session_not_open`, as the API does. The Activity's `code_session`
 * entries are these sessions read as entries.
 */
import { ApiError } from "@/lib/api";
import { pageOf } from "@/mocks/paging";
import type { ActivityEntry, CodeSessionDto, CostReport } from "@/lib/types";

const iso = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const ahead = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString();

function seed(): CodeSessionDto[] {
  const base = {
    org: "acme",
    place: "local" as const,
    provider: null,
    reason: null,
    tokens: null,
    tokens_declared: false,
    closed_at: null,
    workspace_url: null,
    final_head: null,
    revisions: null,
    files_changed: null,
    pushed: null,
    then: null,
    no_change: false,
    revoked_by: null,
    revoke_reason: null,
  };
  return [
    {
      ...base,
      id: "cs-3e8a1f20",
      project: "billing-api",
      project_id: "p-billing",
      work_item_id: "w1",
      work_item_key: "BILL-42",
      user_id: "u-lea",
      user_display: "Léa Martin",
      tool: "claude-code",
      credential: "gateway",
      model: "claude-sonnet",
      status: "open",
      budget_usd: 20,
      spent_usd: 1.37,
      tokens: { input: 212_000, output: 14_000, cache_read: 160_000, cache_write: 20_000 },
      opened_at: iso(34),
      expires_at: ahead(8 * 60 - 34),
      last_seen_at: iso(2),
    },
    {
      ...base,
      id: "cs-91b7c4d5",
      project: "checkout-web",
      project_id: "p-checkout",
      work_item_id: null,
      work_item_key: null,
      user_id: "u-max",
      user_display: "Max Durand",
      tool: "claude-code",
      credential: "subscription",
      provider: "anthropic",
      model: null,
      status: "open",
      budget_usd: null,
      spent_usd: null,
      tokens: { input: 90_000, output: 6_000, cache_read: 400_000, cache_write: 30_000 },
      tokens_declared: true,
      opened_at: iso(12),
      expires_at: ahead(8 * 60 - 12),
      last_seen_at: iso(1),
    },
    {
      ...base,
      id: "cs-d204f6aa",
      project: "billing-api",
      project_id: "p-billing",
      work_item_id: "w2",
      work_item_key: "BILL-14",
      user_id: "u-nina",
      user_display: "Nina Roy",
      tool: "opencode",
      credential: "gateway",
      model: "claude-haiku",
      status: "revoked",
      reason: "revoked",
      budget_usd: 20,
      spent_usd: 0.42,
      opened_at: iso(180),
      expires_at: ahead(300),
      last_seen_at: iso(95),
      closed_at: iso(90),
      revoked_by: "Léa Martin",
      revoke_reason: "Wrong branch: it was working on the release.",
    },
  ];
}

let sessions = seed();

/** Back to the seed: a test starts from the same sessions. */
export function resetCodeSessions(): void {
  sessions = seed();
}

/** The sessions as Activity entries (kind `code_session`): the open ones in flight, the others finished. */
export function codeSessionEntries(): { in_flight: ActivityEntry[]; finished: ActivityEntry[] } {
  const entry = (s: CodeSessionDto): ActivityEntry => ({
    kind: "code_session",
    id: s.id,
    status: s.status,
    project_slug: s.project,
    work_item_id: s.work_item_id,
    work_item_key: s.work_item_key,
    model: s.model,
    initiated_by: s.user_display,
    started_at: s.opened_at,
    ended_at: s.closed_at,
    steps: 0,
    spend:
      s.spent_usd == null
        ? null
        : {
            tokens_in: s.tokens?.input ?? 0,
            tokens_out: s.tokens?.output ?? 0,
            tokens_cached: s.tokens?.cache_read ?? 0,
            tokens_cache_write: s.tokens?.cache_write ?? 0,
            cost_usd: s.spent_usd,
            read_at: iso(0),
            booked: s.status !== "open",
          },
    can_stop: s.status === "open",
    tool: s.tool,
    credential: s.credential,
    person: s.user_display,
    declared_tokens: s.tokens_declared ? s.tokens : null,
  });
  return {
    in_flight: sessions.filter((s) => s.status === "open").map(entry),
    finished: sessions.filter((s) => s.status !== "open").map(entry),
  };
}

/** The spend grouped by person or by code session: the sessions on the organisation's key only (a subscription's spend is unknown). */
export function mockCodeSessionCosts(group: "person" | "code_session", project: string | undefined): CostReport {
  const rows = new Map<string, CostReport["rows"][number]>();
  for (const s of sessions) {
    if (s.spent_usd == null || (project && s.project !== project)) continue;
    const key = group === "person" ? (s.user_display ?? s.user_id) : s.id;
    const row = rows.get(key) ?? { key, cost_usd: 0, cost_eur: 0, tokens_in: 0, tokens_out: 0, tokens_cached: 0, tokens_cache_write: 0, runs: 0 };
    row.cost_usd += s.spent_usd;
    row.cost_eur = row.cost_usd * 0.92;
    row.tokens_in = (row.tokens_in ?? 0) + (s.tokens?.input ?? 0);
    row.tokens_out = (row.tokens_out ?? 0) + (s.tokens?.output ?? 0);
    row.tokens_cached = (row.tokens_cached ?? 0) + (s.tokens?.cache_read ?? 0);
    row.tokens_cache_write = (row.tokens_cache_write ?? 0) + (s.tokens?.cache_write ?? 0);
    row.runs = (row.runs ?? 0) + 1;
    rows.set(key, row);
  }
  const list = [...rows.values()].sort((a, b) => a.key.localeCompare(b.key));
  const sum = (pick: (r: CostReport["rows"][number]) => number) => list.reduce((n, r) => n + pick(r), 0);
  return {
    group_by: group,
    currency: "EUR",
    rows: list,
    total: {
      cost_usd: sum((r) => r.cost_usd),
      cost_eur: sum((r) => r.cost_eur),
      budget_usd: 150,
      tokens_in: sum((r) => r.tokens_in ?? 0),
      tokens_out: sum((r) => r.tokens_out ?? 0),
      tokens_cached: sum((r) => r.tokens_cached ?? 0),
      tokens_cache_write: sum((r) => r.tokens_cache_write ?? 0),
    },
  };
}

/** The code-session routes of the demo; `undefined` for any other path. */
export function codeSessionsApi(method: string, path: string, body: unknown): unknown {
  const [route = "", search = ""] = path.split("?");
  if (method === "GET" && /^\/orgs\/[^/]+\/code-sessions$/.test(route)) {
    const query = new URLSearchParams(search);
    const project = query.get("project");
    const status = query.get("status");
    return pageOf(
      sessions.filter((s) => (!project || s.project === project) && (!status || s.status === status)),
      query,
    );
  }
  // A person's own sessions (the demo's person reads them all: the fixtures carry no signed-in user).
  if (method === "GET" && route === "/me/code-sessions") {
    const query = new URLSearchParams(search);
    const status = query.get("status");
    return pageOf(
      sessions.filter((s) => !status || s.status === status),
      query,
    );
  }
  const revoke = /^\/orgs\/[^/]+\/code-sessions\/([^/]+)\/revoke$/.exec(route);
  if (method === "POST" && revoke) {
    const found = sessions.find((s) => s.id === decodeURIComponent(revoke[1]!));
    if (!found) throw new ApiError(404, { title: "Not Found", detail: "no such code session" });
    const reason = typeof (body as { reason?: unknown })?.reason === "string" ? (body as { reason: string }).reason.trim() : "";
    if (!reason || reason.length > 500) {
      throw new ApiError(422, { title: "Unprocessable Entity", detail: "a revocation needs a reason of 1 to 500 characters" });
    }
    if (found.status !== "open") {
      throw new ApiError(409, { title: "Conflict", detail: "the code session is not open", code: "code_session_not_open" } as never);
    }
    Object.assign(found, { status: "revoked", reason: "revoked", closed_at: iso(0), revoked_by: "Léa Martin", revoke_reason: reason });
    return structuredClone(found);
  }
  return undefined;
}

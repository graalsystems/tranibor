// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  keepPreviousData,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { AgentCatalogue } from "@/components/agents/catalogue";
import { ChannelBadges } from "@/components/agents/channels";
import { LifecycleBadges } from "@/components/agents/lifecycle";
import { ScopeBadge, ScopeFilter } from "@/components/agents/governance";
import { PromotionsWaiting } from "@/components/agents/promotion";
import {
  versionSummary,
  scopeLabel,
  type AgentScope,
} from "@/components/agents/registry";
import { TagFilter, TagList } from "@/components/agents/tags";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { Glossary } from "@/components/glossary";
import { ModelMark } from "@/components/model-mark";
import { Badge, Button, Drawer, ErrorNote, buttonClasses } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api, type AgentsParams } from "@/lib/api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import { nextCursor, useEveryPage } from "@/lib/paging";
import { percent, relative, shortDate, usd } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Agent } from "@/lib/types";

/**
 * The organisation's agents (ADR 0033): the registry, and nothing else (S30-04, plan item 7). The list is
 * the console's table (rule A, ADR 0265): search, sortable columns, pages, ticks with Suspend, Reactivate
 * and Revoke at the top right, and Create opening `/agents/new` (S39-05). The catalogue opens in a drawer;
 * AI clients and their tokens live on the AI clients' page. The filters (scope, tags, starred, awaiting
 * approval, retired) are the server's query parameters; every page of the answer is read before the table
 * (ADR 0265 §6), and the metrics of every agent come in one paged request.
 */
export default function AgentsPage() {
  return (
    <Suspense>
      <Agents />
    </Suspense>
  );
}

/** The words for an agent's operational status; another status shows as the API sends it. */
const STATUS: Record<string, MessageKey> = {
  active: "agents.lifecycle.active",
  suspended: "agents.page.suspended",
  revoked: "agents.page.revoked",
};

/** The agent's page says the same (`AgentStatus`): a gesture the server says the caller may not make is refused. */
const locked = (agent: Agent) => agent.can?.manage === false;

const chip = (active: boolean) =>
  `rounded-pill border px-3 py-1 text-xs ${active ? "border-primary-line bg-primary-subtle text-primary-text" : "border-line text-ink-muted hover:bg-surface-muted"}`;

function Agents() {
  const { t } = useMessages();
  const { org } = useSession();
  const client = useQueryClient();
  // `/agents?catalogue=1`: the way back from the new-agent page's "add one from the catalogue".
  const search = useSearchParams();
  const router = useRouter();
  const catalogue = search.get("catalogue") === "1";
  // `/agents?tag=madr&tag=design`: a filtered list is a link (S40-10); an agent must carry every tag.
  const tags = search.getAll("tag");
  function selectTags(next: string[]) {
    const query = new URLSearchParams(search.toString());
    query.delete("tag");
    for (const tag of next) query.append("tag", tag);
    const text = query.toString();
    router.replace(text ? `/agents?${text}` : "/agents");
  }
  const [awaitingOnly, setOnlyAwaiting] = useState(false);
  const [scope, setScope] = useState<AgentScope | null>(null);
  // The caller's own stars (ADR 0152): a filter the server applies.
  const [onlyStarred, setOnlyStarred] = useState(false);
  // A retired agent is gone for good: it stays readable, but out of the way unless asked for.
  const [showRetired, setShowRetired] = useState(false);
  const [drawer, setDrawer] = useState<"catalogue" | null>(
    catalogue ? "catalogue" : null,
  );
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  const filters: AgentsParams = {
    scope: scope ?? undefined,
    tag: tags,
    starred: onlyStarred,
    sort: "name",
    retired: showRetired,
    awaiting_approval: awaitingOnly,
  };
  const agents = useInfiniteQuery({
    queryKey: ["agents", org, filters],
    queryFn: ({ pageParam }) =>
      api.agentsPage(org, { ...filters, cursor: pageParam, limit: 100 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    // The rows stay while a filter's answer is on its way.
    placeholderData: keepPreviousData,
  });
  useEveryPage(agents);
  const shown = agents.data?.pages.flatMap((page) => page.items);
  // The metrics are paged by name too: read pages until the last agent shown is covered (the names go up).
  const metrics = useInfiniteQuery({
    queryKey: ["agent-metrics", org],
    queryFn: ({ pageParam }) =>
      api.agentMetricsList(org, 30, { cursor: pageParam, limit: 100 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  const metricLines = metrics.data?.pages.flatMap((page) => page.items) ?? [];
  const covered = metricLines.at(-1)?.agent ?? "";
  const furthest = (shown ?? []).reduce(
    (max, a) => (a.slug > max ? a.slug : max),
    "",
  );
  const {
    hasNextPage: moreMetrics,
    isFetchingNextPage: fetchingMetrics,
    fetchNextPage: nextMetrics,
  } = metrics;
  useEffect(() => {
    if (moreMetrics && !fetchingMetrics && covered < furthest)
      void nextMetrics();
  }, [moreMetrics, fetchingMetrics, nextMetrics, covered, furthest]);
  // Releases waiting for approval: the approver's inbox (S40-02b), as a filter chip.
  const waiting = useQuery({
    queryKey: ["agent-releases-pending", org],
    queryFn: () =>
      api.orgAgentReleases(org, "pending_approval", { limit: 200 }),
    retry: false,
  });
  const awaiting = new Set((waiting.data?.items ?? []).map((r) => r.agent));
  const filtered =
    scope !== null || onlyStarred || awaitingOnly || tags.length > 0;
  const parAgent = new Map(metricLines.map((m) => [m.agent, m]));
  const version = (agent: Agent) =>
    agent.versions?.find((v) => v.version === agent.latest_version)?.spec;

  async function settle(result: BulkOutcome) {
    setOutcome(result);
    await client.invalidateQueries({ queryKey: ["agents", org] });
  }
  const setStatus = (rows: Agent[], status: "active" | "suspended" | "revoked") =>
    onEach(
      rows,
      (agent) => agent.slug,
      (agent) => api.updateAgent(org, agent.slug, { status }),
    ).then(settle);

  const bulkActions: BulkAction<Agent>[] = [
    {
      key: "suspend",
      label: t("agents.agentPage.suspend"),
      run: (rows) => setStatus(rows, "suspended"),
      disabled: (rows) =>
        rows.some((agent) => locked(agent) || agent.status !== "active"),
    },
    {
      key: "reactivate",
      label: t("agents.lifecycle.reactivate"),
      run: (rows) => setStatus(rows, "active"),
      disabled: (rows) =>
        rows.some((agent) => locked(agent) || agent.status !== "suspended"),
    },
    {
      key: "revoke",
      label: t("agents.credentials.revoke"),
      tone: "danger",
      // Revoking is final (S18-06): it is confirmed first, as on the agent's page.
      confirm: (rows) =>
        t("agents.page.revokeQuestion", {
          n: rows.length,
          names: rows.map((agent) => agent.slug).join(", "),
        }),
      run: (rows) => setStatus(rows, "revoked"),
      disabled: (rows) =>
        rows.some((agent) => locked(agent) || agent.status === "revoked"),
    },
  ];

  const columns: DataColumn<Agent>[] = [
    {
      key: "name",
      header: t("agents.catalogue.agent"),
      cell: (agent) => (
        <span className="flex flex-col">
          <span data-verbatim>{agent.display_name}</span>
          <span className="font-mono text-xs font-normal text-ink-muted">
            {agent.slug}
          </span>
        </span>
      ),
      sortValue: (agent) => agent.display_name,
    },
    {
      key: "scope",
      header: t("agents.governance.scope"),
      cell: (agent) => (
        <span className="flex flex-col items-start gap-1">
          <ScopeBadge agent={agent} />
          {(agent.tags ?? []).length > 0 && <TagList tags={agent.tags} />}
        </span>
      ),
      sortValue: (agent) =>
        scopeLabel(agent.scope ?? undefined, agent.project ?? null, t),
    },
    {
      key: "kind",
      header: t("agents.page.kind"),
      cell: (agent) =>
        agent.kind === "internal" ? (
          <span className="text-xs text-ink-muted">
            {t("agents.page.internal")}
          </span>
        ) : (
          <Badge tone="accent">
            {agent.kind === "remote"
              ? t("agents.page.remote")
              : t("agents.page.external")}
          </Badge>
        ),
      sortValue: (agent) => agent.kind,
    },
    {
      key: "runtime",
      header: t("agents.page.runtime"),
      cell: (agent) => (
        <span className="text-xs text-ink-muted" data-testid={`runtime-${agent.slug}`}>
          {agent.runtime_kind ? t(`agents.page.runtimeKind.${agent.runtime_kind}`) : "—"}
        </span>
      ),
      sortValue: (agent) => agent.runtime_kind,
    },
    {
      key: "owner",
      header: t("agents.social.owner"),
      cell: (agent) => (
        <span className="text-xs text-ink-muted">{agent.owner ?? "—"}</span>
      ),
      sortValue: (agent) => agent.owner,
    },
    {
      key: "status",
      header: t("agents.page.status"),
      cell: (agent) => (
        <span className="inline-flex flex-wrap items-center gap-1.5">
          <Badge tone={agent.status === "active" ? "ok" : "danger"}>
            {agent.status in STATUS ? t(STATUS[agent.status]!) : agent.status}
          </Badge>
          <LifecycleBadges agent={agent} />
        </span>
      ),
      sortValue: (agent) => `${agent.status} ${agent.lifecycle ?? "active"}`,
    },
    {
      key: "version",
      header: t("agents.definition.version"),
      cell: (agent) => (
        <span className="font-mono">
          <ModelMark model={version(agent)?.model} className="mr-2 align-middle" />
          v{agent.latest_version}
          <span className="ml-2 font-sans text-xs text-ink-muted">
            {versionSummary(version(agent), t)}
          </span>
        </span>
      ),
      sortValue: (agent) => agent.latest_version,
    },
    {
      key: "channels",
      header: t("agents.page.channels"),
      cell: (agent) => (
        <ChannelBadges
          agent={agent}
          pending={awaiting.has(agent.slug) || agent.pending_release != null}
        />
      ),
    },
    {
      key: "social",
      header: t("agents.page.social"),
      align: "right",
      cell: (agent) => (
        <span className="font-mono text-xs" data-testid={`social-${agent.slug}`}>
          {agent.social?.watchers ?? 0} / {agent.social?.stars ?? 0} /{" "}
          {agent.social?.forks ?? 0}
        </span>
      ),
      // The stars are what the registry is sorted on (ADR 0152).
      sortValue: (agent) => agent.social?.stars ?? 0,
    },
    {
      key: "runs",
      header: t("agents.page.runs"),
      align: "right",
      cell: (agent) => (
        <span className="font-mono">{parAgent.get(agent.slug)?.runs ?? "—"}</span>
      ),
      sortValue: (agent) => parAgent.get(agent.slug)?.runs,
    },
    {
      key: "cost",
      header: t("agents.page.cost"),
      align: "right",
      cell: (agent) => {
        const m = parAgent.get(agent.slug);
        return <span className="font-mono">{m ? usd(m.cost_usd) : "—"}</span>;
      },
      sortValue: (agent) => parAgent.get(agent.slug)?.cost_usd,
    },
    {
      key: "success",
      header: t("agents.page.successRate"),
      align: "right",
      cell: (agent) => {
        const rate = parAgent.get(agent.slug)?.success_rate;
        return <span className="font-mono">{rate != null ? percent(rate) : "—"}</span>;
      },
      sortValue: (agent) => parAgent.get(agent.slug)?.success_rate,
    },
    {
      key: "lastRun",
      header: t("agents.page.lastRun"),
      cell: (agent) => (
        <span
          className="text-xs"
          title={agent.last_run_at ? shortDate(agent.last_run_at) : undefined}
        >
          {agent.last_run_at ? relative(agent.last_run_at) : t("agents.page.never")}
        </span>
      ),
      sortValue: (agent) => agent.last_run_at,
    },
    {
      key: "created",
      header: t("agents.page.created"),
      cell: (agent) => (
        <span className="text-xs">
          {agent.created_at ? shortDate(agent.created_at) : "—"}
        </span>
      ),
      sortValue: (agent) => agent.created_at,
    },
  ];

  const empty = !filtered ? (
    <>
      <strong className="block">{t("agents.page.noAgent")}</strong>
      {t("agents.page.noAgentBody")}
    </>
  ) : tags.length > 0 ? (
    <>
      <strong className="block">
        {t("agents.page.noTagged", { tags: tags.join(" + ") })}
      </strong>
      <button type="button" className="underline" onClick={() => selectTags([])}>
        {t("agents.page.clearTags")}
      </button>
      {(scope !== null || awaitingOnly) && t("agents.page.orAnotherScope")}
    </>
  ) : (
    <>
      <strong className="block">
        {awaitingOnly && scope === null
          ? t("agents.page.noReleaseWaiting")
          : t("agents.page.noScoped", {
              scope: scopeLabel(scope ?? undefined, null, t).toLowerCase(),
            })}
      </strong>
      {t("agents.page.pickAnother")}
    </>
  );

  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("agents.page.title")}
        description={t("agents.page.description")}
        actions={
          <>
            <Button onClick={() => setDrawer("catalogue")}>
              {t("agents.page.addFromCatalogue")}
            </Button>
            <Link href="/agents/import" className={buttonClasses("secondary")}>
              {t("agents.page.import")}
            </Link>
          </>
        }
      />
      <Glossary ici="agents" />
      <PromotionsWaiting org={org} />
      {outcome && <BulkOutcomeNote outcome={outcome} testId="agents-bulk-outcome" />}
      {agents.error ? (
        <ErrorNote>{String(agents.error)}</ErrorNote>
      ) : !shown ? (
        <p className="text-sm text-ink-muted">{t("agents.page.reading")}</p>
      ) : (
        <DataTable
          rows={shown}
          columns={columns}
          rowKey={(agent) => agent.slug}
          searchText={(agent) =>
            [
              agent.slug,
              agent.display_name,
              agent.description ?? "",
              agent.owner ?? "",
              agent.kind,
              agent.status,
              agent.lifecycle ?? "",
              agent.project ?? "",
              ...(agent.tags ?? []),
            ].join(" ")
          }
          searchPlaceholder={t("agents.page.findPlaceholder")}
          rowHref={(agent) => `/agents/${encodeURIComponent(agent.slug)}`}
          bulkActions={bulkActions}
          createHref="/agents/new"
          createLabel={t("agents.newAgent.title")}
          caption={t("agents.page.registry")}
          testId="registry"
          rowTestId={(agent) => `agent-${agent.slug}`}
          initialSort={{ key: "name", direction: "asc" }}
          empty={empty}
          toolbar={
            <div className="flex flex-wrap items-center gap-2">
              <ScopeFilter value={scope} onChange={setScope} />
              {awaiting.size > 0 && (
                <button
                  type="button"
                  aria-pressed={awaitingOnly}
                  onClick={() => setOnlyAwaiting(!awaitingOnly)}
                  data-testid="awaiting-chip"
                  className={chip(awaitingOnly)}
                >
                  {t("agents.page.awaiting")}
                </button>
              )}
              <button
                type="button"
                aria-pressed={onlyStarred}
                onClick={() => setOnlyStarred(!onlyStarred)}
                data-testid="starred-chip"
                className={chip(onlyStarred)}
              >
                {t("agents.social.starred")}
              </button>
              <button
                type="button"
                aria-pressed={showRetired}
                onClick={() => setShowRetired(!showRetired)}
                data-testid="retired-chip"
                className={chip(showRetired)}
              >
                {t("agents.page.showRetired")}
              </button>
              <TagFilter agents={shown} value={tags} onChange={selectTags} />
            </div>
          }
        />
      )}
      <Drawer
        open={drawer === "catalogue"}
        onClose={() => setDrawer(null)}
        title={t("agents.page.addFromCatalogue")}
      >
        <AgentCatalogue org={org} />
      </Drawer>
    </div>
  );
}

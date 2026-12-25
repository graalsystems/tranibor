// SPDX-License-Identifier: Apache-2.0
"use client";

import { PlaceName } from "@/components/space/place-name";
import { useRecordVisit } from "@/lib/use-recents";
import { ImportedBadge } from "@/components/imported-badge";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import dynamic from "next/dynamic";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { use, useState } from "react";
import { AgentFacts } from "@/components/agents/facts";
import { AgentGuardrailsTab } from "@/components/agents/guardrails-view";
import { AgentMemorySearch } from "@/components/agents/memory-search";
import { DeleteAgent, LifecyclePanel } from "@/components/agents/lifecycle";
import { LifecycleTab } from "@/components/agents/releases";
import {
  CatalogueWarning,
  ForkDialog,
  ReasonNote,
  ScopePanel,
  UpstreamBanner,
} from "@/components/agents/governance";
import { ForksPanel, SocialBar } from "@/components/agents/social";
import { AgentAccessCard } from "@/components/agents/access-view";
import { AskedForCard } from "@/components/agents/asked-for";
import { AgentComposition } from "@/components/agents/composition";
import { AgentContents } from "@/components/agents/contents-view";
import { DefinitionView } from "@/components/agents/definition-view";
import { AgentDetailsCard } from "@/components/agents/details";
import { PromotionPanel } from "@/components/agents/promotion";
import { History } from "@/components/agents/history";
import {
  BUILD_POLL_MS,
  buildInProgress,
  latestRuntime,
} from "@/components/agents/runtime-row";
import { useTokens } from "@/lib/use-tokens";
import { TokensAndCostPanel } from "@/components/spend/tokens-panel";
import {
  CardChangedWarning,
  RemoteDefinition,
  a2aOf,
} from "@/components/remote/remote-definition";
import { RemoteAgentForm } from "@/components/remote/remote-agent-form";
import { clientState, readOnly } from "@/components/agents/registry";
import {
  Badge,
  Breadcrumbs,
  Button,
  Card,
  Empty,
  ErrorNote,
  ReadState,
  Heading,
  Input,
  Select,
  StateBadge,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
  Tabs,
  tabClasses,
} from "@/components/ui";
import {
  canEdit,
  currentVersion,
  parseCompare,
  versionOf,
} from "@/lib/agent-versions";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { percent, relative, shortDate, usd } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import { useSession } from "@/lib/session";
import type { Agent, AgentStopResult } from "@/lib/types";
import { StopWithReason } from "@/components/activity/stop";

// The builder is loaded when the Definition tab is opened (S32-01).
const AgentBuilder = dynamic(
  () => import("@/components/agents/builder").then((m) => m.AgentBuilder),
  {
    loading: () => <BuilderLoading />,
  },
);

function BuilderLoading() {
  const { t } = useMessages();
  return (
    <p className="text-sm text-ink-muted">
      {t("agents.newAgent.loadingBuilder")}
    </p>
  );
}

/** The tabs of an agent's page (S30-05, plan item 7): one subject each. */
const AGENT_TABS: ReadonlyArray<{
  id:
    | "overview"
    | "definition"
    | "contents"
    | "history"
    | "forks"
    | "lifecycle"
    | "runs"
    | "access"
    | "guardrails";
  label: MessageKey;
}> = [
  { id: "overview", label: "agents.agentPage.tab.overview" },
  { id: "definition", label: "agents.agentPage.tab.definition" },
  // A version's raw content as files, read as in an editor (S90-24): spec, instructions, source, skills.
  { id: "contents", label: "agents.agentPage.tab.contents" },
  { id: "history", label: "agents.history.title" },
  { id: "forks", label: "agents.social.forks" },
  { id: "lifecycle", label: "agents.agentPage.tab.lifecycle" },
  { id: "runs", label: "agents.agentPage.tab.runs" },
  { id: "access", label: "agents.agentPage.tab.access" },
  { id: "guardrails", label: "agents.guardrails.title" },
];
type AgentTab = (typeof AGENT_TABS)[number]["id"];

/**
 * An agent of the registry, in tabs (S30-05): what it did and cost (overview), what it is (its current
 * version, and publishing the next), its versions, its runs, and what it may reach (access — and,
 * for an external agent, the clients that act as it). The tab is in the address: a link names it.
 */
export default function AgentPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { t } = useMessages();
  const { slug } = use(params);
  const { org } = useSession();
  const pathname = usePathname();
  const router = useRouter();
  const search = useSearchParams();
  const requested =
    search.get("tab") === "versions" ? "history" : search.get("tab"); // the former name still opens History
  const onglet: AgentTab = AGENT_TABS.some((o) => o.id === requested)
    ? (requested as AgentTab)
    : "overview";
  const agent = useQuery({
    queryKey: ["agent", org, slug],
    queryFn: () => api.agent(org, slug),
    // A hosted zip version builds at publication: the page asks again until its build has ended (S41-12).
    refetchInterval: (query) =>
      buildInProgress(latestRuntime(query.state.data)) ? BUILD_POLL_MS : false,
  });
  useRecordVisit("agent", `/agents/${slug}`, agent.data?.display_name);
  const [forking, setForking] = useState(false);
  if (agent.error) return <ErrorNote>{String(agent.error)}</ErrorNote>;
  if (!agent.data) return <Empty>{t("agents.agentPage.reading")}</Empty>;
  const a = agent.data;
  return (
    <div className="space-y-6">
      <Breadcrumbs
        steps={[
          { href: "/agents", label: t("agents.page.title") },
          { label: <span data-verbatim>{a.display_name}</span> },
        ]}
      />
      {/* The top block (OR-1204-05..07): name, the gestures at the top right, what it is and where each
          fact comes from, its description and tags (edited here, said once), and who follows it. */}
      <section
        className="space-y-3 border-b border-line pb-4"
        aria-label={a.display_name}
        data-testid="agent-top"
      >
        <OrgPageHeader
          title={<span data-verbatim>{a.display_name}</span>}
          eyebrow={<span className="font-mono">{a.slug}</span>}
          actions={
            <AgentActions
              org={org}
              agent={a}
              onFork={() => setForking(true)}
              onDeleted={() => router.push("/agents")}
            />
          }
        />
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
          <AgentFacts agent={a} pathname={pathname} />
          {a.owner && (
            <span className="text-xs text-ink-muted">
              {t("agents.agentPage.ownedBy", { owner: a.owner })}
            </span>
          )}
          {a.expires_at && (
            <span className="text-xs text-ink-muted">
              {t("agents.agentPage.expires", { when: shortDate(a.expires_at) })}
            </span>
          )}
        </div>
        <AgentDetailsCard
          key={`${a.slug}-${a.display_name}-${a.description}-${(a.tags ?? []).join(",")}`}
          header
          org={org}
          agent={a}
        />
        <SocialBar org={org} agent={a} forksHref={`${pathname}?tab=forks`} />
      </section>
      <ReasonNote agent={a} />
      <UpstreamBanner agent={a} />
      <ForkDialog
        key={`${a.slug}-${a.latest_version}`}
        org={org}
        agent={a}
        open={forking}
        onClose={() => setForking(false)}
      />
      <Tabs
        aria-label={t("agents.agentPage.sections", { name: a.display_name })}
      >
        {AGENT_TABS.map((o) => (
          <Link
            key={o.id}
            href={o.id === "overview" ? pathname : `${pathname}?tab=${o.id}`}
            aria-current={o.id === onglet ? "page" : undefined}
            className={tabClasses(o.id === onglet)}
          >
            {t(o.label)}
          </Link>
        ))}
      </Tabs>
      {onglet === "overview" && (
        <>
          {a.kind !== "external" && <AgentComposition org={org} agent={a} />}
          {a.kind === "internal" && <AgentMemorySearch org={org} agent={a} />}
          {a.kind === "remote" && <RemoteDrift org={org} slug={slug} />}
          {a.can?.manage === true && a.scope !== "platform" && (
            <div id="agent-scope" className="scroll-mt-4">
              <Card title={t("agents.governance.scope")}>
                <ScopePanel org={org} agent={a} />
              </Card>
            </div>
          )}
          <PromotionPanel org={org} agent={a} />
          <AgentMetrics org={org} slug={slug} />
          {/* The organisation's report narrowed to this agent, in every project (S64-07). */}
          <TokensAndCostPanel
            filter={{ agent: slug }}
            groups={["model", "stage", "workflow", "run"]}
          />
        </>
      )}
      {onglet === "definition" && <Definition org={org} agent={a} />}
      {onglet === "contents" && (
        <AgentContents
          org={org}
          agent={a}
          version={askedVersion(search)}
          file={search.get("file")}
          against={askedVersion(search, "against")}
        />
      )}
      {onglet === "forks" && <ForksPanel org={org} agent={a} />}
      {onglet === "history" && (
        <History
          org={org}
          agent={a}
          compare={parseCompare(search.get("compare"))}
        />
      )}
      {onglet === "lifecycle" && (
        <LifecycleTab org={org} agent={a}>
          <Card title={t("agents.agentPage.status")}>
            <LifecyclePanel
              org={org}
              agent={a}
              disabled={a.can?.manage === false || readOnly(a)}
            />
            <div className="mt-3 border-t border-line pt-3">
              <DeleteAgent
                org={org}
                agent={a}
                onDeleted={() => router.push("/agents")}
              />
            </div>
          </Card>
        </LifecycleTab>
      )}
      {onglet === "runs" && <Runs org={org} slug={slug} />}
      {onglet === "guardrails" && (
        <AgentGuardrailsTab
          org={org}
          agent={a}
          project={search.get("project")}
          version={
            search.get("version") ? Number(search.get("version")) : undefined
          }
        />
      )}
      {onglet === "access" && (
        <>
          <AgentAccessCard
            org={org}
            slug={slug}
            project={search.get("project")}
            version={
              search.get("version") ? Number(search.get("version")) : undefined
            }
          />
          <AskedForCard org={org} slug={slug} canPropose={canEdit(a)} />
          {a.kind === "external" && <Clients org={org} slug={slug} />}
        </>
      )}
    </div>
  );
}

/**
 * The gestures on the agent, at the top right of its page (OR-1204-05, owner review of 2026-12-04): fork,
 * suspend or reactivate, revoke, stop, delete. Each says itself what it does and asks before it acts.
 */
function AgentActions({
  org,
  agent,
  onFork,
  onDeleted,
}: {
  org: string;
  agent: Agent;
  onFork: () => void;
  onDeleted: () => void;
}) {
  const { t } = useMessages();
  return (
    <div
      role="group"
      aria-label={t("agents.agentPage.actions")}
      className="flex max-w-xl flex-wrap items-start justify-end gap-2"
      data-testid="agent-actions"
    >
      {(agent.can?.fork_scopes ?? []).length > 0 && (
        <Button
          size="sm"
          onClick={onFork}
          title={t("agents.agentPage.forkHint")}
        >
          {t("agents.governance.fork")}
        </Button>
      )}
      <AgentStatus org={org} agent={agent} />
      <AgentStop org={org} agent={agent} />
      <DeleteAgent org={org} agent={agent} onDeleted={onDeleted} />
    </div>
  );
}

/** Suspend, reactivate, revoke: the revocation is re-read on every call (S18-06). */
function AgentStatus({ org, agent }: { org: string; agent: Agent }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [erreur, setErreur] = useState<string | null>(null);
  const [aConfirmer, setAConfirmer] = useState(false);
  async function passer(status: "active" | "suspended" | "revoked") {
    setErreur(null);
    try {
      await api.updateAgent(org, agent.slug, { status });
      setAConfirmer(false);
      await client.invalidateQueries({ queryKey: ["agent", org, agent.slug] });
      await client.invalidateQueries({ queryKey: ["agents", org] });
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      );
    }
  }
  if (agent.status === "revoked") return null;
  const locked = agent.can?.manage === false;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {agent.status === "active" ? (
        <Button
          size="sm"
          disabled={locked}
          onClick={() => void passer("suspended")}
        >
          {t("agents.agentPage.suspend")}
        </Button>
      ) : (
        <Button
          size="sm"
          disabled={locked}
          onClick={() => void passer("active")}
        >
          {t("agents.lifecycle.reactivate")}
        </Button>
      )}
      {aConfirmer ? (
        <span className="inline-flex items-center gap-2 text-sm">
          {t("agents.agentPage.revokedForGood")}
          <Button
            size="sm"
            tone="danger"
            onClick={() => void passer("revoked")}
          >
            {t("agents.credentials.revoke")}
          </Button>
          <Button size="sm" onClick={() => setAConfirmer(false)}>
            {t("agents.common.cancel")}
          </Button>
        </span>
      ) : (
        <Button
          size="sm"
          tone="danger"
          disabled={locked}
          onClick={() => setAConfirmer(true)}
        >
          {t("agents.agentPage.revokeEllipsis")}
        </Button>
      )}
      {erreur && <ErrorNote>{erreur}</ErrorNote>}
    </div>
  );
}

/**
 * Stop the agent (S64-06, ADR 0142 §4): it is suspended first, then its runs in flight in every project
 * are cancelled, its open sessions closed and its conversation turns cancelled. The answer's counts are
 * shown, with what could not be stopped now. Resuming is "Reactivate"; nothing restarts on its own.
 */
function AgentStop({ org, agent }: { org: string; agent: Agent }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [result, setResult] = useState<AgentStopResult | null>(null);
  if (agent.status === "revoked") return null;
  const plural = (n: number, one: MessageKey, many: MessageKey) =>
    n === 1 ? t(one) : t(many, { count: n });
  return (
    <div className="space-y-2" data-testid="agent-stop">
      <StopWithReason
        disabled={agent.can?.manage === false}
        question={
          <>
            {t("agents.agentPage.stopA")}{" "}
            <strong>{t("agents.agentPage.stopSuspended")}</strong>
            {t("agents.agentPage.stopB")}
          </>
        }
        confirm={t("agents.agentPage.stop")}
        action={async (reason) => {
          const answer = await api.stopAgent(org, agent.slug, reason);
          setResult(answer);
          await client.invalidateQueries({
            queryKey: ["agent", org, agent.slug],
          });
          await client.invalidateQueries({ queryKey: ["agents", org] });
        }}
      >
        {t("agents.agentPage.stopEllipsis")}
      </StopWithReason>
      {result && (
        <div role="status" className="text-sm" data-testid="agent-stop-result">
          <p>
            {t("agents.agentPage.suspended")}{" "}
            {plural(
              result.runs_cancelled,
              "agents.agentPage.runsOne",
              "agents.agentPage.runsMany",
            )}
            ,{" "}
            {plural(
              result.sessions_closed,
              "agents.agentPage.sessionsOne",
              "agents.agentPage.sessionsMany",
            )}
            ,{" "}
            {plural(
              result.turns_cancelled,
              "agents.agentPage.turnsOne",
              "agents.agentPage.turnsMany",
            )}
            .
          </p>
          {(result.not_stopped ?? []).length > 0 && (
            <>
              <p className="text-warn">{t("agents.agentPage.notStopped")}</p>
              <ul className="list-disc pl-5 text-xs text-ink-muted">
                {(result.not_stopped ?? []).map((item) => (
                  <li key={`${item.kind}-${item.id}`}>
                    <span data-verbatim>
                      {item.kind} {item.id}
                    </span>
                    : {item.detail}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </div>
  );
}

/** Its runs over 30 days, their outcome, their cost (models and tools), per project; its day. */
function AgentMetrics({ org, slug }: { org: string; slug: string }) {
  const { t } = useMessages();
  const metrics = useQuery({
    queryKey: ["agent-metrics", org, slug],
    queryFn: () => api.agentMetrics(org, slug),
  });
  if (metrics.error) return <ErrorNote>{String(metrics.error)}</ErrorNote>;
  const m = metrics.data;
  return (
    <Card title={t("agents.agentPage.last30")}>
      {!m ? (
        <p className="text-sm text-ink-muted">{t("agents.common.reading")}</p>
      ) : (
        <div className="space-y-3" data-testid="measures">
          <dl className="grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
            <div>
              <dt className="text-xs text-ink-muted">
                {t("agents.agentPage.tab.runs")}
              </dt>
              <dd>
                {t("agents.agentPage.runsLine", {
                  runs: m.runs ?? 0,
                  succeeded: m.succeeded ?? 0,
                  failed: m.failed ?? 0,
                })}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-ink-muted">
                {t("agents.page.successRate")}
              </dt>
              <dd>{m.success_rate == null ? "—" : percent(m.success_rate)}</dd>
            </div>
            <div>
              <dt className="text-xs text-ink-muted">
                {t("agents.agentPage.cost")}
              </dt>
              <dd>
                {usd(m.cost_usd ?? 0)}
                {Object.entries(m.cost_by_kind ?? {}).length > 0 && (
                  <span className="ml-1 text-xs text-ink-muted">
                    (
                    {Object.entries(m.cost_by_kind ?? {})
                      .map(([sorte, cout]) => `${sorte} ${usd(cout)}`)
                      .join(", ")}
                    )
                  </span>
                )}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-ink-muted">
                {t("agents.agentPage.today")}
              </dt>
              <dd>
                {usd(m.spent_today_usd ?? 0)}
                {m.daily_budget_usd != null &&
                  t("agents.agentPage.ofBudget", {
                    budget: usd(m.daily_budget_usd),
                  })}
              </dd>
            </div>
          </dl>
          {(m.by_project ?? []).length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-ink-muted">
                  <tr>
                    <th className="py-1 font-normal">
                      {t("agents.trial.project")}
                    </th>
                    <th className="py-1 font-normal">
                      {t("agents.agentPage.tab.runs")}
                    </th>
                    <th className="py-1 font-normal">
                      {t("agents.agentPage.cost")}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {(m.by_project ?? []).map((row) => (
                    <tr key={row.project} className="border-t border-line">
                      <td className="py-1">{row.project}</td>
                      <td>{row.runs}</td>
                      <td>{usd(row.cost_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

/** A remote agent whose latest run stopped on a card that moved says so, with the way out (ADR 0062). */
function RemoteDrift({ org, slug }: { org: string; slug: string }) {
  const runs = useQuery({
    queryKey: ["agent-runs-latest", org, slug],
    queryFn: () => api.agentRuns(org, slug, { limit: 1 }),
  });
  const latest = runs.data?.items[0];
  return latest?.result?.reason === "remote_card_changed" ? (
    <CardChangedWarning slug={slug} />
  ) : null;
}

/** What the agent is: a remote agent shows its pinned card, any other its versions (S30-05, S40-12). */
function Definition({ org, agent }: { org: string; agent: Agent }) {
  const courante = [...(agent.versions ?? [])].sort(
    (a, b) => b.version - a.version,
  )[0];
  if (agent.kind === "remote" && courante && a2aOf(courante.spec))
    return <RemoteVersion org={org} agent={agent} />;
  return <AcpDefinition org={org} agent={agent} />;
}

/** A remote agent has no model, backend or skills: its next version is the card read again. */
function RemoteVersion({ org, agent }: { org: string; agent: Agent }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const courante = [...(agent.versions ?? [])].sort(
    (a, b) => b.version - a.version,
  )[0]!;
  return (
    <>
      <RemoteDefinition spec={courante.spec} version={courante.version} />
      {agent.status !== "revoked" && (
        <section className="space-y-3" aria-labelledby="new-version-title">
          <Heading as="h2" size="md" id="new-version-title">
            {t("agents.agentPage.newVersion", {
              version: agent.latest_version + 1,
            })}
          </Heading>
          <RemoteAgentForm
            key={agent.latest_version}
            org={org}
            existing={{ agent, spec: courante.spec }}
            onDone={() =>
              void client.invalidateQueries({
                queryKey: ["agent", org, agent.slug],
              })
            }
          />
        </section>
      )}
    </>
  );
}

/**
 * What the agent is (S40-12, ADR 0076): one version, read-only and grouped. Editing is a deliberate mode
 * (`?edit=1`), based on the version shown; leaving it, by publishing or discarding, comes back here.
 */
function AcpDefinition({ org, agent }: { org: string; agent: Agent }) {
  const { t } = useMessages();
  const router = useRouter();
  const search = useSearchParams();
  const asked = Number(search.get("version"));
  const shown =
    Number.isInteger(asked) && asked > 0 && versionOf(agent, asked)
      ? asked
      : null;
  const editing = search.get("edit") === "1" && canEdit(agent);
  // The publication message lives HERE: the editor stays mounted while the published version arrives.
  const [publiee, setPubliee] = useState<string | null>(null);
  const base = versionOf(agent, shown ?? currentVersion(agent));
  const leave = () =>
    router.replace(
      `/agents/${agent.slug}?tab=definition${shown ? `&version=${shown}` : ""}`,
    );
  return (
    <>
      {editing ? (
        // No card around the builder: it lays out its own two columns, and a card's padding took the width (S39-05).
        <section className="space-y-3" aria-labelledby="edit-title">
          <Heading as="h2" size="md" id="edit-title">
            {t("agents.agentPage.editing", {
              base: base?.version ?? "\u2014",
              next: agent.latest_version + 1,
            })}
          </Heading>
          <CatalogueWarning agent={agent} />
          <AgentBuilder
            org={org}
            mode={{ kind: "version", agent }}
            start={base?.spec ?? {}}
            onDone={(message) => {
              setPubliee(message);
              router.replace(`/agents/${agent.slug}?tab=definition`);
            }}
            onCancel={leave}
          />
        </section>
      ) : (
        <>
          <CatalogueWarning agent={agent} />
          <DefinitionView org={org} agent={agent} version={shown} />
        </>
      )}
      {publiee && (
        <p className="text-sm" role="status">
          {publiee}
        </p>
      )}
    </>
  );
}

/** The version `?version=` names, when it is a positive whole number; null otherwise (the current one). */
function askedVersion(search: Pick<URLSearchParams, "get">, key = "version"): number | null {
  const asked = Number(search.get(key));
  return Number.isInteger(asked) && asked > 0 ? asked : null;
}

/** Its latest runs, across the projects one may read (S30-05): one request. */
function Runs({ org, slug }: { org: string; slug: string }) {
  const { t } = useMessages();
  const runs = useInfiniteQuery({
    queryKey: ["agent-runs", org, slug],
    queryFn: ({ pageParam }) =>
      api.agentRuns(org, slug, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  const rows = runs.data?.pages.flatMap((page) => page.items);
  if (!rows) return <ReadState lecture={runs} quoi="the agent's runs" />;
  if (rows.length === 0)
    return (
      <Empty title={t("agents.agentPage.noRun")}>
        {t("agents.agentPage.noRunBody")}
      </Empty>
    );
  return (
    <Card
      title={t("agents.agentPage.latestRuns")}
      padding="none"
      className="overflow-hidden"
    >
      <Table
        aria-label={t("agents.agentPage.tab.runs")}
        data-testid="agent-runs"
      >
        <THead>
          <TR>
            <TH>{t("agents.agentPage.started")}</TH>
            <TH>{t("agents.trial.project")}</TH>
            <TH>{t("agents.agentPage.stage")}</TH>
            <TH>{t("agents.page.status")}</TH>
            <TH align="right">{t("agents.agentPage.cost")}</TH>
          </TR>
        </THead>
        <TBody>
          {rows.map((run) => (
            <TR key={run.id} interactive>
              <TD className="font-mono text-xs">
                {run.started_at ? shortDate(run.started_at) : "—"}
              </TD>
              <TD>
                <PlaceName slug={run.project_slug} />
              </TD>
              <TD>
                <Link
                  href={`/p/${run.project_slug}/runs/${run.id}`}
                  className="hover:underline"
                >
                  {t("agents.agentPage.attempt", {
                    stage: run.stage_role,
                    attempt: run.attempt ?? "",
                  })}
                </Link>
                <ImportedBadge imported={run.imported} className="ml-2" />
              </TD>
              <TD>
                <StateBadge
                  state={run.status}
                  kind={
                    run.status === "succeeded"
                      ? "terminal"
                      : run.status === "failed"
                        ? "blocked"
                        : "work"
                  }
                />
              </TD>
              <TD align="right" className="font-mono">
                {usd(run.cost_usd ?? 0)}
              </TD>
            </TR>
          ))}
        </TBody>
      </Table>
      {runs.hasNextPage && (
        <div className="p-3">
          <Button
            size="sm"
            onClick={() => void runs.fetchNextPage()}
            disabled={runs.isFetchingNextPage}
          >
            {t("agents.common.more")}
          </Button>
        </div>
      )}
    </Card>
  );
}

/** The MCP clients that embody this agent: when each one called, with what; attach, detach. */
function Clients({ org, slug }: { org: string; slug: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const links = useInfiniteQuery({
    queryKey: ["agent-credentials", org, slug],
    queryFn: ({ pageParam }) =>
      api.agentCredentials(org, slug, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  const attached = links.data?.pages.flatMap((page) => page.items) ?? [];
  // The picker asks the server for MCP tokens by name (ADR 0206): the first page, a search, "More".
  const [recherche, setRecherche] = useState("");
  const [filtre, setFiltre] = useState("");
  const tokens = useTokens({ kind: "mcp", q: filtre });
  const [choisi, setChoisi] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const rattaches = new Set(attached.map((l) => l.token_id));
  const libres = tokens.rows.filter((j) => !rattaches.has(j.id));
  async function agir(gesture: () => Promise<unknown>) {
    setErreur(null);
    try {
      await gesture();
      setChoisi("");
      await client.invalidateQueries({
        queryKey: ["agent-credentials", org, slug],
      });
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      );
    }
  }
  return (
    <Card title={t("agents.agentPage.clients")}>
      <div className="space-y-3">
        {attached.length === 0 ? (
          <p className="text-sm text-ink-muted">
            {t("agents.agentPage.noClient")}
          </p>
        ) : (
          <ul className="space-y-2" data-testid="agent-clients">
            {attached.map((lien) => {
              const state = clientState(lien);
              return (
                <li
                  key={lien.id}
                  className="flex flex-wrap items-center gap-3 text-sm"
                >
                  <span className="font-medium">
                    {lien.token_name ?? lien.client_id ?? lien.kind}
                  </span>
                  <Badge
                    tone={
                      state.connecte
                        ? state.recent
                          ? "ok"
                          : "neutral"
                        : "neutral"
                    }
                  >
                    {state.connecte
                      ? t("agents.catalogue.connected")
                      : t("agents.mcpClients.neverCalled")}
                  </Badge>
                  <span className="text-xs text-ink-muted">
                    {lien.last_used_at
                      ? t("agents.mcpClients.lastCall", {
                          when: relative(lien.last_used_at),
                        })
                      : lien.kind}
                    {lien.last_client ? ` · ${lien.last_client}` : ""}
                    {lien.created_by
                      ? t("agents.agentPage.attachedBy", {
                          who: lien.created_by,
                        })
                      : ""}
                  </span>
                  <span className="ml-auto">
                    <Button
                      size="sm"
                      onClick={() =>
                        void agir(() =>
                          api.detachAgentCredential(org, slug, lien.id),
                        )
                      }
                    >
                      {t("agents.agentPage.detach")}
                    </Button>
                  </span>
                </li>
              );
            })}
          </ul>
        )}
        {links.hasNextPage && (
          <Button
            size="sm"
            onClick={() => void links.fetchNextPage()}
            disabled={links.isFetchingNextPage}
          >
            {t("agents.common.more")}
          </Button>
        )}
        {(libres.length > 0 || filtre !== "" || tokens.hasNextPage) && (
          <form
            className="flex flex-wrap items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              void agir(() => api.attachAgentToken(org, slug, choisi));
            }}
          >
            <label className="space-y-1">
              <span className="text-xs text-ink-muted">
                {t("agents.agentPage.attachToken")}
              </span>
              <Select
                value={choisi}
                onChange={(e) => setChoisi(e.target.value)}
              >
                <option value="">—</option>
                {libres.map((j) => (
                  <option key={j.id} value={j.id}>
                    {j.name}
                  </option>
                ))}
              </Select>
            </label>
            <Button size="sm" type="submit" disabled={!choisi}>
              {t("agents.agentPage.attach")}
            </Button>
            <Input
              type="search"
              aria-label={t("agents.agentPage.findToken")}
              placeholder={t("agents.agentPage.findTokenPlaceholder")}
              value={recherche}
              onChange={(e) => setRecherche(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  setFiltre(recherche.trim());
                }
              }}
              className="max-w-xs"
            />
            {tokens.hasNextPage && (
              <Button
                size="sm"
                type="button"
                onClick={() => void tokens.fetchNextPage()}
                disabled={tokens.isFetchingNextPage}
              >
                {t("agents.common.more")}
              </Button>
            )}
          </form>
        )}
        {erreur && <ErrorNote>{erreur}</ErrorNote>}
      </div>
    </Card>
  );
}

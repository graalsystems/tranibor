// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { use } from "react";
import { api } from "@/lib/api";
import { intlLocale, percent, toSentenceCase, usd } from "@/lib/format";
import { CrossBackendCard } from "@/components/cross-backend-card";
import { ProjectHealthCard } from "@/components/project-health-card";
import { CostGraph } from "@/components/cost-graph";
import { TokensAndCostPanel } from "@/components/spend/tokens-panel";
import type { DoraMetric } from "@/lib/types";
import { DiscussionsAbout } from "@/components/ask/discussions-about";
import { GettingStarted } from "@/components/getting-started";
import {
  Card,
  CostChip,
  Empty,
  ErrorNote,
  ReadState,
  Label,
  Stat,
  StateBadge,
} from "@/components/ui";
import { Activity, GitMerge, Timer, Wallet } from "lucide-react";
import { acceptanceRate } from "@/lib/neutral-names";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { runStatusWord } from "@/lib/statuses";

export default function ProjectOverview({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { t } = useMessages();
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const costs = useQuery({
    queryKey: ["costs", slug],
    queryFn: () => api.costs(slug, "day"),
  });
  // By NATURE: a catalogue tool call costs like a model, and used to melt
  // into the same total. An expense one does not see is an expense one does not cap.
  const parNature = useQuery({
    queryKey: ["costs", slug, "kind"],
    queryFn: () => api.costs(slug, "kind"),
  });
  const items = useQuery({
    queryKey: ["items", slug],
    queryFn: () => api.allWorkItems(slug),
  });
  const dora = useQuery({
    queryKey: ["dora", slug],
    queryFn: () => api.dora(slug),
  });
  // While the project is not active, its provisioning is followed here: the wizard
  // redirected to this page and nothing there said where the steps stood.
  const enCours =
    project.data?.status != null && project.data.status !== "active";
  const provisioning = useQuery({
    queryKey: ["provision", slug],
    queryFn: () => api.provisionStatus(slug),
    enabled: enCours,
    refetchInterval: enCours ? 3_000 : false,
  });

  if (project.error)
    return <ErrorNote>{(project.error as Error).message}</ErrorNote>;
  const stats = project.data?.stats;
  const rows = costs.data?.rows ?? [];
  const actifs = stats?.active_work_items ?? 0;

  return (
    <div className="space-y-6">
      <GettingStarted slug={slug} />
      {enCours && !provisioning.data && (
        <ReadState
          lecture={provisioning}
          quoi={t("project.home.readProvisioning")}
        />
      )}
      {enCours && provisioning.data && (
        <Card
          eyebrow={t("project.home.provisioning")}
          title={`${toSentenceCase(runStatusWord(provisioning.data.status, t))} · ${provisioning.data.current_step ?? "—"}`}
          verbatimTitle
        >
          <ol className="space-y-1 text-sm">
            {provisioning.data.steps.map((step) => (
              <li key={step.name} className="flex items-start gap-2">
                <StateBadge
                  state={step.status}
                  display={toSentenceCase(runStatusWord(step.status, t))}
                  kind={
                    step.status === "succeeded"
                      ? "terminal"
                      : step.status === "failed"
                        ? "blocked"
                        : "wait"
                  }
                />
                <span>
                  {step.name}
                  {step.message && (
                    <span className="block text-xs text-ink-muted">
                      {step.message}
                    </span>
                  )}
                  {step.remediation && (
                    <span className="block text-xs text-warn">
                      {step.remediation}
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ol>
          {provisioning.data.steps.length === 0 && (
            <Empty>{t("project.home.waitingFirstStep")}</Empty>
          )}
        </Card>
      )}
      <div className="grid grid-cols-2 border border-line md:grid-cols-3">
        <div className="p-6">
          <Stat
            value={actifs}
            label={t("project.home.activeTickets")}
            tone={actifs > 0 ? "accent" : "ink"}
            icon={Activity}
            hue={1}
          />
        </div>
        <div className="border-l border-line p-6">
          <Stat
            value={percent(acceptanceRate(stats))}
            label={t("project.home.firstPass")}
            icon={GitMerge}
            hue={6}
          />
        </div>
        <div className="border-t border-line p-6 md:border-t-0 md:border-l">
          <Stat
            value={
              stats?.cycle_time_p50_hours
                ? `${stats.cycle_time_p50_hours.toLocaleString(intlLocale(), { maximumFractionDigits: 1 })} h`
                : "—"
            }
            label={t("project.home.cycleTime")}
            icon={Timer}
            hue={5}
          />
        </div>
      </div>

      <Card
        eyebrow={t("project.home.cost")}
        title={t("project.home.last14")}
        icon={Wallet}
        hue={7}
        action={
          <span className="flex gap-3 text-xs">
            <Link
              href={`/costs?project=${slug}`}
              className="text-ink-muted hover:text-ink"
            >
              {t("project.home.spendBy")}
            </Link>
            <a
              href={api.costsCsvUrl(slug, "day")}
              className="text-ink-muted hover:text-ink"
              download
            >
              {t("project.home.exportCsv")}
            </a>
          </span>
        }
      >
        {!costs.data ? (
          <ReadState lecture={costs} quoi={t("project.home.readCosts")} />
        ) : rows.length === 0 ? (
          <Empty icon={Wallet} hue={7}>
            {t("project.home.noSpend")}
          </Empty>
        ) : (
          <>
            <CostGraph rows={rows} />
            <div className="mt-4 flex flex-wrap gap-x-10 gap-y-3">
              <Stat
                value={usd(costs.data?.total.cost_usd)}
                label={t("project.home.total")}
              />
              <Stat
                // In dollars, as declared: the 0.92 rate hard-coded here did not follow the API's.
                value={
                  costs.data?.total.budget_usd
                    ? usd(costs.data.total.budget_usd)
                    : "—"
                }
                label={t("project.home.dailyBudget")}
              />
              {(costs.data?.discussions_about?.count ?? 0) > 0 && (
                <Stat
                  value={usd(costs.data?.discussions_about?.spent_usd)}
                  label={t("project.home.discussionsAbout", {
                    count: costs.data?.discussions_about?.count ?? 0,
                  })}
                />
              )}
              {(parNature.data?.rows ?? [])
                .filter((row) => row.key === "tool")
                .map((row) => {
                  const calls = row.runs ?? 0;
                  return (
                    <Stat
                      key={row.key}
                      value={usd(row.cost_usd)}
                      label={t(
                        calls > 1
                          ? "project.home.toolsMany"
                          : "project.home.toolsOne",
                        { count: calls },
                      )}
                    />
                  );
                })}
            </div>
          </>
        )}
      </Card>

      {/* Where the work comes from, how it ends and who carries its decisions, week by week (ADR 0347). */}
      <ProjectHealthCard slug={slug} />

      {/* What the project spent, in tokens as in money, by model, agent, workflow and run (S64-07). */}
      <TokensAndCostPanel
        project={slug}
        groups={["model", "agent", "workflow", "run", "assistant"]}
      />

      <Card eyebrow={t("project.home.delivery")} title="DORA">
        {dora.data === undefined ? (
          <ReadState lecture={dora} quoi={t("project.home.readDora")} />
        ) : dora.data.deployments === 0 ? (
          <Empty>{t("project.home.noDeployment")}</Empty>
        ) : (
          <div className="grid border-t border-line sm:grid-cols-2 lg:grid-cols-4">
            <Metric
              label={t("project.home.deploymentFrequency")}
              metric={dora.data.deployment_frequency}
            />
            <Metric
              label={t("project.home.leadTime")}
              metric={dora.data.lead_time}
            />
            <Metric
              label={t("project.home.changeFailureRate")}
              metric={dora.data.change_failure_rate}
              ratio
            />
            <Metric
              label={t("project.home.timeToRestore")}
              metric={dora.data.time_to_restore}
            />
          </div>
        )}
      </Card>

      <CrossBackendCard slug={slug} />

      <Card
        eyebrow={t("project.home.tickets")}
        title={t("project.home.mostRecent")}
        padding="none"
        className="overflow-hidden"
      >
        <div className="px-6 pb-2">
          {!items.data ? (
            <div className="pb-4">
              <ReadState lecture={items} quoi={t("project.home.readTickets")} />
            </div>
          ) : items.data.items.length === 0 ? (
            <div className="pb-4">
              <Empty>{t("project.home.noTicket")}</Empty>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table>
                <thead>
                  <tr>
                    <th>{t("project.home.ticket")}</th>
                    <th>{t("project.home.title")}</th>
                    <th>{t("project.home.state")}</th>
                    <th>{t("project.home.size")}</th>
                    <th className="text-right">{t("project.item.cost")}</th>
                  </tr>
                </thead>
                <tbody>
                  {(items.data?.items ?? []).slice(0, 8).map((item) => (
                    <tr
                      key={item.id}
                      className="transition-colors hover:bg-surface-muted"
                    >
                      <td className="whitespace-nowrap text-ink-muted">
                        {item.tracker_key}
                      </td>
                      <td>
                        <Link
                          href={`/p/${slug}/items/${item.id}`}
                          className="no-underline hover:underline"
                        >
                          {item.title}
                        </Link>
                      </td>
                      <td>
                        <StateBadge
                          state={item.state}
                          display={item.state_display}
                          outcome={item.state_outcome}
                        />
                      </td>
                      <td className="text-ink-muted">{item.size ?? "—"}</td>
                      <td className="text-right">
                        <CostChip costUsd={item.totals?.cost_usd} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </Card>

      <DiscussionsAbout focus={{ kind: "project", ref: slug }} />
    </div>
  );
}

const LEVELS: Record<
  string,
  { label: MessageKey; tone: "ok" | "warn" | "danger" | "ink" }
> = {
  elite: { label: "project.home.levelElite", tone: "ok" },
  high: { label: "project.home.levelHigh", tone: "ok" },
  medium: { label: "project.home.levelMedium", tone: "warn" },
  low: { label: "project.home.levelLow", tone: "danger" },
};

function Metric({
  label,
  metric,
  ratio,
}: {
  label: string;
  metric: DoraMetric;
  ratio?: boolean;
}) {
  const { t } = useMessages();
  const level = LEVELS[metric.level ?? ""] ?? {
    label: "project.home.noVerdict",
    tone: "ink" as const,
  };
  const value =
    metric.value === null || metric.value === undefined
      ? "—"
      : ratio
        ? percent(metric.value)
        : `${metric.value.toLocaleString(intlLocale(), { maximumFractionDigits: 2 })} ${metric.unit ?? ""}`.trim();
  return (
    <div className="border-line p-5 sm:[&:nth-child(n+2)]:border-l lg:[&:nth-child(n+2)]:border-l">
      <Label>{label}</Label>
      <p className="mt-2 font-display text-2xl leading-none font-bold tracking-tight tabular-nums">
        {value}
      </p>
      <p className="mt-3 text-xs text-ink-muted">
        <span
          className={
            {
              ok: "text-ok",
              warn: "text-warn",
              danger: "text-danger-text",
              ink: "text-ink-muted",
            }[level.tone]
          }
        >
          {t(level.label)}
        </span>
        {metric.sample
          ? t("project.home.samples", { count: metric.sample })
          : t("project.home.notEnoughData")}
      </p>
    </div>
  );
}

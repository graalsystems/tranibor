// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Alert,
  Badge,
  Card,
  Code,
  Empty,
  ReadState,
  TBody,
  TD,
  TH,
  THead,
  TR,
  Table,
} from "@/components/ui";
import { api } from "@/lib/api";
import { duration, relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { ExecutorCapacity, PlatformCapacity } from "@/lib/types";

/** How often the card reads again: the occupation moves with every run. */
const REFRESH_MS = 30_000;

/** Seconds between `since` and `now`, both ISO instants; null when `since` is absent. */
export function waitedSeconds(since: string | null | undefined, now: string): number | null {
  if (!since) return null;
  return Math.max(0, (new Date(now).getTime() - new Date(since).getTime()) / 1000);
}

/** A report older than twice the reporting period: its worker stopped reporting (or stopped). */
export function isStale(report: ExecutorCapacity, capacity: PlatformCapacity): boolean {
  const age = waitedSeconds(report.reported_at, capacity.read_at);
  return age === null || age > 2 * capacity.report_every_s;
}

/**
 * The runs' capacity and its occupation (ADR 0340): how many runs hold a slot and how many wait, per
 * project, with the longest wait; and, for the platform's administrator, what the executor runs with (its
 * caps, its runs' pod, its warm pool), as its worker last reported it. An organisation's administrator sees
 * their own projects' occupation and wait, and nothing of the instance's settings: the API decides.
 */
export function CapacityCard() {
  const { t } = useMessages();
  const capacity = useQuery({
    queryKey: ["platform-capacity"],
    queryFn: () => api.platformCapacity(),
    refetchInterval: REFRESH_MS,
  });
  const data = capacity.data;
  const platform = data?.scope === "platform";
  const projects = data?.projects ?? [];
  const reports = data?.executors ?? [];
  const caps = reports[0];
  const cap = (value: number | undefined) =>
    value ? String(value) : t("admin.capacity.noCeiling");
  return (
    <Card title={t("admin.capacity.title")} className="lg:col-span-2" data-testid="capacity-card">
      <p className="mb-3 text-xs text-ink-muted">
        {platform ? t("admin.capacity.introPlatform") : t("admin.capacity.introOrganisations")}
      </p>
      {data?.dashboard_url && (
        <p className="mb-3 text-xs">
          <a className="underline" href={data.dashboard_url} target="_blank" rel="noreferrer">
            {t("admin.capacity.dashboard")}
          </a>
        </p>
      )}
      <ReadState lecture={capacity} quoi={t("admin.capacity.reading")} />
      {data && (
        <>
          <dl className="mb-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4" data-testid="capacity-totals">
            <Figure
              label={t("admin.capacity.agentsRunning")}
              value={platform && caps?.max_active ? `${data.agents_running} / ${caps.max_active}` : String(data.agents_running)}
            />
            <Figure
              label={t("admin.capacity.jobsRunning")}
              value={platform && caps?.max_active_jobs ? `${data.jobs_running} / ${caps.max_active_jobs}` : String(data.jobs_running)}
            />
            <Figure label={t("admin.capacity.queued")} value={String(data.queued)} />
            <Figure
              label={t("admin.capacity.longestWait")}
              value={duration(waitedSeconds(data.oldest_queued_at, data.read_at))}
            />
          </dl>
          {projects.length === 0 ? (
            <Empty>{t("admin.capacity.idle")}</Empty>
          ) : (
            <Table data-testid="capacity-projects">
              <THead>
                <TR>
                  <TH>{t("admin.capacity.project")}</TH>
                  <TH align="right">{t("admin.capacity.agents")}</TH>
                  <TH align="right">{t("admin.capacity.jobs")}</TH>
                  <TH align="right">{t("admin.capacity.waiting")}</TH>
                  <TH align="right">{t("admin.capacity.wait")}</TH>
                </TR>
              </THead>
              <TBody>
                {projects.map((line) => {
                  const share = platform ? (caps?.max_active_per_project ?? 0) : 0;
                  const agents = line.agents_running ?? 0;
                  return (
                    <TR key={`${line.org}/${line.project}`} data-testid={`capacity-${line.org}-${line.project}`}>
                      <TD>
                        <span className="font-mono" data-verbatim>
                          {line.org}/{line.project}
                        </span>
                      </TD>
                      <TD align="right">
                        {share ? `${agents} / ${share}` : agents}
                        {share > 0 && agents >= share && (
                          <Badge tone="warn" className="ml-2">
                            {t("admin.capacity.atShare")}
                          </Badge>
                        )}
                      </TD>
                      <TD align="right">{line.jobs_running ?? 0}</TD>
                      <TD align="right">{line.queued ?? 0}</TD>
                      <TD align="right">{duration(waitedSeconds(line.oldest_queued_at, data.read_at))}</TD>
                    </TR>
                  );
                })}
              </TBody>
            </Table>
          )}
          {platform && reports.length === 0 && (
            <p className="mt-4 text-xs text-ink-muted">{t("admin.capacity.noReport")}</p>
          )}
          {platform &&
            reports.map((report) => (
              <ExecutorSettings key={report.executor} report={report} capacity={data} cap={cap} />
            ))}
        </>
      )}
    </Card>
  );
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="text-lg font-medium tabular-nums">{value}</dd>
    </div>
  );
}

function ExecutorSettings({
  report,
  capacity,
  cap,
}: {
  report: ExecutorCapacity;
  capacity: PlatformCapacity;
  cap: (value: number | undefined) => string;
}) {
  const { t } = useMessages();
  const shape = report.shape;
  const pool = report.warm_pool;
  const resources = (values: Record<string, string> | undefined) =>
    values && Object.keys(values).length
      ? Object.entries(values)
          .map(([name, value]) => `${value} ${name}`)
          .join(", ")
      : "—";
  return (
    <section className="mt-5 border-t border-line pt-4 text-xs" data-testid={`capacity-executor-${report.executor}`}>
      <h3 className="mb-2 flex flex-wrap items-center gap-2 text-sm font-medium">
        <span className="font-mono" data-verbatim>
          {report.executor}
        </span>
        {report.namespace && <Code>{report.namespace}</Code>}
        <span className="font-normal text-ink-muted">
          {t("admin.capacity.reported", { when: relative(report.reported_at) })}
        </span>
        {isStale(report, capacity) && <Badge tone="warn">{t("admin.capacity.stale")}</Badge>}
      </h3>
      <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-2">
        <Setting label={t("admin.capacity.agentSlots")} value={cap(report.max_active)} />
        <Setting label={t("admin.capacity.jobSlots")} value={cap(report.max_active_jobs)} />
        <Setting label={t("admin.capacity.share")} value={cap(report.max_active_per_project)} />
        {pool && (
          <Setting
            label={t("admin.capacity.warmPool")}
            value={t("admin.capacity.warmPoolValue", { ready: pool.ready ?? 0, desired: pool.desired ?? 0 })}
          />
        )}
        {report.agent_isolation && <Setting label={t("admin.capacity.isolation")} value={report.agent_isolation} />}
        {shape?.runtime_class && <Setting label={t("admin.capacity.runtimeClass")} value={shape.runtime_class} />}
        {shape && <Setting label={t("admin.capacity.podRequests")} value={resources(shape.requests)} />}
        {shape && <Setting label={t("admin.capacity.podLimits")} value={resources(shape.limits)} />}
        {report.usage && (
          <Setting
            label={t("admin.capacity.usage")}
            value={t("admin.capacity.usageValue", {
              pods: report.usage.pods ?? 0,
              cpu: report.usage.cpu ?? "—",
              memory: report.usage.memory ?? "—",
            })}
          />
        )}
      </dl>
      {shape && (shape.containers ?? []).length > 0 && (
        <ul className="mt-2 space-y-0.5 text-ink-muted" data-testid="capacity-containers">
          {(shape.containers ?? []).map((container) => (
            <li key={container.name}>
              <span className="font-mono" data-verbatim>
                {container.name}
              </span>
              {container.role && container.role !== "main" ? ` (${container.role})` : ""}:{" "}
              {t("admin.capacity.containerLine", {
                requests: resources(container.requests),
                limits: resources(container.limits),
              })}
            </li>
          ))}
        </ul>
      )}
      {shape && (shape.volumes ?? []).length > 0 && (
        <ul className="mt-2 space-y-0.5 text-ink-muted" data-testid="capacity-volumes">
          {(shape.volumes ?? []).map((volume) => (
            <li key={volume.name}>
              {volume.kind === "scratch"
                ? t("admin.capacity.scratch", { name: volume.name, size: volume.size ?? "—" })
                : t("admin.capacity.workspace", {
                    name: volume.name,
                    size: volume.size ?? "—",
                    storageClass: volume.storage_class ?? t("admin.capacity.defaultClass"),
                  })}
            </li>
          ))}
        </ul>
      )}
      {(report.quotas ?? []).length > 0 && (
        <ul className="mt-2 space-y-0.5 text-ink-muted" data-testid="capacity-quotas">
          {(report.quotas ?? []).map((quota) => (
            <li key={quota.name}>
              {t("admin.capacity.quota", { name: quota.name })}{" "}
              <span className="font-mono" data-verbatim>
                {Object.keys(quota.hard ?? {})
                  .sort()
                  .map((resource) => `${resource} ${quota.used?.[resource] ?? "0"} / ${quota.hard?.[resource]}`)
                  .join(", ")}
              </span>
            </li>
          ))}
        </ul>
      )}
      {(report.gaps ?? []).length > 0 && (
        <Alert tone="warn" className="mt-3" title={t("admin.capacity.gaps")}>
          <ul>
            {(report.gaps ?? []).map((gap) => (
              <li key={gap}>{gap}</li>
            ))}
          </ul>
        </Alert>
      )}
    </section>
  );
}

function Setting({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="font-mono" data-verbatim>
        {value}
      </dd>
    </div>
  );
}

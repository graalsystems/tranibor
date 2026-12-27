// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
import {
  Alert,
  Badge,
  Card,
  Disclosure,
  Empty,
  ReadState,
  TBody,
  TD,
  TH,
  THead,
  TR,
  Table,
  buttonClasses,
} from "@/components/ui";
import { api } from "@/lib/api";
import { duration, relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { bytes, cpuCores, formatBytes, formatCores, formatQuota, quotaNumber } from "@/lib/quantity";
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
    <Card
      title={t("admin.capacity.title")}
      className="lg:col-span-2"
      data-testid="capacity-card"
      action={
        data?.dashboard_url ? (
          <a
            className={buttonClasses("secondary", "sm")}
            href={data.dashboard_url}
            target="_blank"
            rel="noreferrer"
          >
            {t("admin.capacity.dashboard")}
            <ExternalLink aria-hidden className="size-3" strokeWidth={1.75} />
          </a>
        ) : undefined
      }
    >
      <p className="mb-3 text-xs text-ink-muted">
        {platform ? t("admin.capacity.introPlatform") : t("admin.capacity.introOrganisations")}
      </p>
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
                      <TD align="right">
                        {line.queued ?? 0}
                        {(line.queued_by_organisation_limit ?? 0) > 0 && (
                          <Badge tone="warn" className="ml-2">
                            {t("admin.capacity.byOrganisationLimit", {
                              count: line.queued_by_organisation_limit ?? 0,
                            })}
                          </Badge>
                        )}
                      </TD>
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

/** The executors' names as a person reads them; another executor keeps its own. */
const EXECUTORS: Record<string, MessageKey> = {
  agent_sandbox: "admin.capacity.executor.agent_sandbox",
  k8s_job: "admin.capacity.executor.k8s_job",
};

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
  const volumes = shape?.volumes ?? [];
  const scratch = volumes
    .filter((volume) => volume.kind === "scratch")
    .reduce((total, volume) => total + (bytes(volume.size) ?? 0), 0);
  const label = EXECUTORS[report.executor];
  return (
    <section className="mt-5 border-t border-line pt-4" data-testid={`capacity-executor-${report.executor}`}>
      <h3
        className="mb-3 flex flex-wrap items-baseline gap-x-2 text-sm font-medium"
        title={report.namespace ? t("admin.capacity.namespace", { namespace: report.namespace }) : undefined}
      >
        {label ? t(label) : report.executor}
        <span className="text-xs font-normal text-ink-muted">
          {t("admin.capacity.reported", { when: relative(report.reported_at) })}
        </span>
        {isStale(report, capacity) && <Badge tone="warn">{t("admin.capacity.stale")}</Badge>}
      </h3>
      <div className="grid gap-x-8 gap-y-4 text-xs sm:grid-cols-2 lg:grid-cols-3">
        <Group title={t("admin.capacity.slots")}>
          <Setting label={t("admin.capacity.agentSlots")} value={cap(report.max_active)} />
          <Setting label={t("admin.capacity.share")} value={cap(report.max_active_per_project)} />
          <Setting label={t("admin.capacity.jobSlots")} value={cap(report.max_active_jobs)} />
          {pool && (
            <Setting
              label={t("admin.capacity.warmPool")}
              value={t("admin.capacity.warmPoolValue", { ready: pool.ready ?? 0, desired: pool.desired ?? 0 })}
            />
          )}
        </Group>
        {shape && (
          <Group title={t("admin.capacity.pod")}>
            <Setting
              label={t("admin.capacity.isolation")}
              value={[report.agent_isolation, shape.runtime_class].filter(Boolean).join(", ") || "—"}
            />
            <Setting label={t("admin.capacity.podRequests")} value={resources(shape.requests)} />
            <Setting label={t("admin.capacity.podLimits")} value={resources(shape.limits)} />
            {volumes
              .filter((volume) => volume.kind !== "scratch")
              .map((volume) => (
                <Setting
                  key={volume.name}
                  label={t("admin.capacity.workspace")}
                  value={t("admin.capacity.workspaceValue", {
                    size: formatBytes(bytes(volume.size)),
                    storageClass: volume.storage_class ?? t("admin.capacity.defaultClass"),
                  })}
                />
              ))}
            {scratch > 0 && <Setting label={t("admin.capacity.scratch")} value={formatBytes(scratch)} />}
          </Group>
        )}
        {report.usage && (
          <Group title={t("admin.capacity.usage")}>
            <Setting label={t("admin.capacity.usagePods")} value={String(report.usage.pods ?? 0)} />
            <Setting label={t("admin.capacity.usageCpu")} value={formatCores(cpuCores(report.usage.cpu))} />
            <Setting label={t("admin.capacity.usageMemory")} value={formatBytes(bytes(report.usage.memory))} />
          </Group>
        )}
      </div>
      <QuotaMeters report={report} />
      {shape && (shape.containers ?? []).length > 0 && (
        <Disclosure className="mt-4" title={t("admin.capacity.containers")}>
          <ul className="space-y-1 text-xs text-ink-muted" data-testid="capacity-containers">
            {(shape.containers ?? []).map((container) => (
              <li key={container.name}>
                <span className="text-ink">{container.name}</span>
                {container.role && container.role !== "main" ? ` (${container.role})` : ""} :{" "}
                {t("admin.capacity.containerLine", {
                  requests: resources(container.requests),
                  limits: resources(container.limits),
                })}
              </li>
            ))}
            {volumes
              .filter((volume) => volume.kind === "scratch")
              .map((volume) => (
                <li key={volume.name}>
                  {t("admin.capacity.scratchLine", { name: volume.name, size: formatBytes(bytes(volume.size)) })}
                </li>
              ))}
          </ul>
        </Disclosure>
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

/** A pod's or a container's CPU and memory, in cores and Gi: "1.1 cores · 1.3 Gi". */
function resources(values: Record<string, string> | undefined): string {
  if (!values || Object.keys(values).length === 0) return "—";
  const parts = [];
  if (values.cpu) parts.push(formatCores(cpuCores(values.cpu)));
  if (values.memory) parts.push(formatBytes(bytes(values.memory)));
  return parts.join(" · ") || "—";
}

/** The quota resources in reading order, then any other the cluster names. */
const QUOTA_ORDER = [
  "requests.cpu",
  "limits.cpu",
  "requests.memory",
  "limits.memory",
  "requests.storage",
  "persistentvolumeclaims",
  "pods",
];
const BY_CLASS = /^(.+)\.storageclass\.storage\.k8s\.io\/(requests\.storage|persistentvolumeclaims)$/;
const QUOTA_LABELS: Record<string, MessageKey> = {
  "requests.cpu": "admin.capacity.quota.requestsCpu",
  cpu: "admin.capacity.quota.requestsCpu",
  "limits.cpu": "admin.capacity.quota.limitsCpu",
  "requests.memory": "admin.capacity.quota.requestsMemory",
  memory: "admin.capacity.quota.requestsMemory",
  "limits.memory": "admin.capacity.quota.limitsMemory",
  "requests.storage": "admin.capacity.quota.storage",
  persistentvolumeclaims: "admin.capacity.quota.volumes",
  pods: "admin.capacity.quota.pods",
  "count/pods": "admin.capacity.quota.pods",
  "services.loadbalancers": "admin.capacity.quota.loadBalancers",
  "count/services.loadbalancers": "admin.capacity.quota.loadBalancers",
};

type QuotaRow = { key: string; quota: string; resource: string; used: number; hard: number; order: number };

/** Every resource of every quota the namespace holds, as "used of allowed" with a bar. */
function QuotaMeters({ report }: { report: ExecutorCapacity }) {
  const { t } = useMessages();
  const rows: QuotaRow[] = [];
  for (const quota of report.quotas ?? []) {
    for (const [resource, raw] of Object.entries(quota.hard ?? {})) {
      const hard = quotaNumber(resource, raw);
      const used = quotaNumber(resource, quota.used?.[resource] ?? "0") ?? 0;
      // Nothing allowed and nothing taken (a quota that forbids load balancers): nothing to watch.
      if (hard === null || (hard === 0 && used === 0)) continue;
      const known = QUOTA_ORDER.indexOf(resource);
      const order = known >= 0 ? known : BY_CLASS.test(resource) ? QUOTA_ORDER.length : QUOTA_ORDER.length + 1;
      rows.push({ key: `${quota.name}/${resource}`, quota: quota.name, resource, used, hard, order });
    }
  }
  if (rows.length === 0) return null;
  rows.sort((a, b) => a.order - b.order || a.resource.localeCompare(b.resource));
  const name = (resource: string) => {
    const byClass = BY_CLASS.exec(resource);
    if (byClass) {
      return t(
        byClass[2] === "requests.storage" ? "admin.capacity.quota.classStorage" : "admin.capacity.quota.classVolumes",
        { storageClass: byClass[1] ?? "" },
      );
    }
    const known = QUOTA_LABELS[resource];
    return known ? t(known) : resource;
  };
  return (
    <div className="mt-4">
      <h4 className="mb-2 text-xs font-medium text-ink">{t("admin.capacity.quotas")}</h4>
      <ul className="grid gap-x-8 gap-y-2.5 text-xs sm:grid-cols-2 lg:grid-cols-3" data-testid="capacity-quotas">
        {rows.map((row) => {
          const share = row.hard > 0 ? Math.min(100, Math.round((row.used / row.hard) * 100)) : 100;
          const label = name(row.resource);
          const said = t("admin.capacity.quota.value", {
            used: formatQuota(row.resource, row.used),
            hard: formatQuota(row.resource, row.hard),
          });
          return (
            <li key={row.key} className="space-y-1" title={t("admin.capacity.quota.source", { quota: row.quota })}>
              <div className="flex justify-between gap-3">
                <span className="text-ink">{label}</span>
                <span className="tabular-nums text-ink-muted">{said}</span>
              </div>
              <div
                role="meter"
                aria-label={label}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={share}
                aria-valuetext={said}
                className="h-1.5 w-full overflow-hidden rounded-pill bg-surface-muted"
              >
                <div
                  className={share >= 100 ? "h-full bg-failed" : share >= 80 ? "h-full bg-warn" : "h-full bg-primary"}
                  style={{ width: `${share}%` }}
                />
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <h4 className="mb-1.5 font-medium text-ink">{title}</h4>
      <dl className="space-y-1">{children}</dl>
    </div>
  );
}

function Setting({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="text-right tabular-nums text-ink">{value}</dd>
    </div>
  );
}

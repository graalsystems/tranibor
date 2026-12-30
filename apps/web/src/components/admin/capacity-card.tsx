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
import { cn } from "@/lib/cn";
import { duration, relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { bytes, cpuCores, formatBytes, formatCores, formatQuotaUse, quotaNumber } from "@/lib/quantity";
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
  const usage = report.usage;
  const volumes = shape?.volumes ?? [];
  const workspaces = volumes.filter((volume) => volume.kind !== "scratch");
  const scratches = volumes.filter((volume) => volume.kind === "scratch");
  const scratch = scratches.reduce((total, volume) => total + (bytes(volume.size) ?? 0), 0);
  const runClasses = runStorageClasses(capacity.executors ?? [], report.namespace);
  const quotas = quotaRows(report);
  const of = (family: Family) => quotas.filter((row) => row.family === family);
  const cpu = of("cpu");
  const memory = of("memory");
  const storage = of("storage");
  const other = of("other");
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
      <dl className="mb-4 grid grid-cols-2 gap-x-8 gap-y-3 text-xs sm:grid-cols-3 lg:grid-cols-6" data-testid="capacity-slots">
        <Fact label={t("admin.capacity.agentSlots")} value={cap(report.max_active)} />
        <Fact label={t("admin.capacity.share")} value={cap(report.max_active_per_project)} />
        <Fact label={t("admin.capacity.jobSlots")} value={cap(report.max_active_jobs)} />
        {pool && (
          <Fact
            label={t("admin.capacity.warmPool")}
            value={t("admin.capacity.warmPoolValue", { ready: pool.ready ?? 0, desired: pool.desired ?? 0 })}
          />
        )}
        {usage && <Fact label={t("admin.capacity.usagePods")} value={String(usage.pods ?? 0)} />}
        {shape && (
          <Fact
            label={t("admin.capacity.isolation")}
            value={[report.agent_isolation, shape.runtime_class].filter(Boolean).join(", ") || "—"}
          />
        )}
      </dl>
      {quotas.length > 0 && <p className="mb-2 text-xs text-ink-muted">{t("admin.capacity.quotaScope")}</p>}
      <div className="grid gap-3 text-xs lg:grid-cols-2" data-testid="capacity-resources">
        {(cpu.length > 0 || shape || usage) && (
          <Resource name="cpu" title={t("admin.capacity.resource.cpu")} rows={cpu}>
            {shape && (
              <>
                <Setting label={t("admin.capacity.podRequests")} value={formatCores(cpuCores(shape.requests?.cpu))} />
                <Setting label={t("admin.capacity.podLimits")} value={formatCores(cpuCores(shape.limits?.cpu))} />
              </>
            )}
            {usage && <Setting label={t("admin.capacity.usage")} value={formatCores(cpuCores(usage.cpu))} />}
          </Resource>
        )}
        {(memory.length > 0 || shape || usage) && (
          <Resource name="memory" title={t("admin.capacity.resource.memory")} rows={memory}>
            {shape && (
              <>
                <Setting label={t("admin.capacity.podRequests")} value={formatBytes(bytes(shape.requests?.memory))} />
                <Setting label={t("admin.capacity.podLimits")} value={formatBytes(bytes(shape.limits?.memory))} />
              </>
            )}
            {usage && <Setting label={t("admin.capacity.usage")} value={formatBytes(bytes(usage.memory))} />}
          </Resource>
        )}
        {(storage.length > 0 || volumes.length > 0) && (
          <Resource name="storage" title={t("admin.capacity.resource.storage")} rows={storage} runClasses={runClasses}>
            {workspaces.map((volume) => (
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
          </Resource>
        )}
        {other.length > 0 && <Resource name="other" title={t("admin.capacity.resource.other")} rows={other} />}
      </div>
      {shape && (shape.containers ?? []).length > 0 && (
        <Disclosure className="mt-4" title={t("admin.capacity.containers")}>
          <Table data-testid="capacity-containers">
            <THead>
              <TR>
                <TH>{t("admin.capacity.container")}</TH>
                <TH align="right">{t("admin.capacity.quota.requestsCpu")}</TH>
                <TH align="right">{t("admin.capacity.quota.limitsCpu")}</TH>
                <TH align="right">{t("admin.capacity.quota.requestsMemory")}</TH>
                <TH align="right">{t("admin.capacity.quota.limitsMemory")}</TH>
              </TR>
            </THead>
            <TBody>
              {(shape.containers ?? []).map((container) => (
                <TR key={container.name}>
                  <TD>
                    {container.name}
                    {container.role && container.role !== "main" && (
                      <span className="text-ink-muted"> ({container.role})</span>
                    )}
                  </TD>
                  <TD align="right">{formatCores(cpuCores(container.requests?.cpu))}</TD>
                  <TD align="right">{formatCores(cpuCores(container.limits?.cpu))}</TD>
                  <TD align="right">{formatBytes(bytes(container.requests?.memory))}</TD>
                  <TD align="right">{formatBytes(bytes(container.limits?.memory))}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
          <ul className="mt-2 space-y-1 px-3 text-xs text-ink-muted">
            {scratches.map((volume) => (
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

/**
 * The storage classes the runs of a namespace claim their volumes on, every executor's; null when one takes
 * the cluster's default or when a pod could not be read: the class is then not known, and not guessed.
 */
export function runStorageClasses(
  reports: ExecutorCapacity[],
  namespace: string | null | undefined,
): Set<string> | null {
  const classes = new Set<string>();
  for (const report of reports.filter((one) => one.namespace === namespace)) {
    if (!report.shape) return null;
    for (const volume of report.shape.volumes ?? []) {
      if (volume.kind === "scratch") continue;
      if (!volume.storage_class) return null;
      classes.add(volume.storage_class);
    }
  }
  return classes;
}

type Family = "cpu" | "memory" | "storage" | "other";

/** What a quota's resource bounds: its family, its place in it, and its name in and out of its group. */
const QUOTAS: Record<string, { family: Family; order: number; short: MessageKey; full: MessageKey }> = {
  "requests.cpu": { family: "cpu", order: 0, short: "admin.capacity.quota.reserved", full: "admin.capacity.quota.requestsCpu" },
  cpu: { family: "cpu", order: 0, short: "admin.capacity.quota.reserved", full: "admin.capacity.quota.requestsCpu" },
  "limits.cpu": { family: "cpu", order: 1, short: "admin.capacity.quota.ceiling", full: "admin.capacity.quota.limitsCpu" },
  "requests.memory": { family: "memory", order: 0, short: "admin.capacity.quota.reserved", full: "admin.capacity.quota.requestsMemory" },
  memory: { family: "memory", order: 0, short: "admin.capacity.quota.reserved", full: "admin.capacity.quota.requestsMemory" },
  "limits.memory": { family: "memory", order: 1, short: "admin.capacity.quota.ceiling", full: "admin.capacity.quota.limitsMemory" },
  "requests.storage": { family: "storage", order: 0, short: "admin.capacity.quota.size", full: "admin.capacity.quota.storage" },
  persistentvolumeclaims: { family: "storage", order: 1, short: "admin.capacity.quota.volumes", full: "admin.capacity.quota.volumes" },
  "count/persistentvolumeclaims": { family: "storage", order: 1, short: "admin.capacity.quota.volumes", full: "admin.capacity.quota.volumes" },
  pods: { family: "other", order: 0, short: "admin.capacity.quota.pods", full: "admin.capacity.quota.pods" },
  "count/pods": { family: "other", order: 0, short: "admin.capacity.quota.pods", full: "admin.capacity.quota.pods" },
  "services.loadbalancers": { family: "other", order: 1, short: "admin.capacity.quota.loadBalancers", full: "admin.capacity.quota.loadBalancers" },
  "count/services.loadbalancers": { family: "other", order: 1, short: "admin.capacity.quota.loadBalancers", full: "admin.capacity.quota.loadBalancers" },
};
const BY_CLASS = /^(.+)\.storageclass\.storage\.k8s\.io\/(requests\.storage|persistentvolumeclaims)$/;

type QuotaRow = {
  key: string;
  quota: string;
  resource: string;
  family: Family;
  order: number;
  /** The storage class the quota bounds, for a quota by class. */
  storageClass?: string;
  used: number;
  hard: number;
};

/** Every resource of every quota the namespace holds, in reading order. */
function quotaRows(report: ExecutorCapacity): QuotaRow[] {
  const rows: QuotaRow[] = [];
  for (const quota of report.quotas ?? []) {
    for (const [resource, raw] of Object.entries(quota.hard ?? {})) {
      const hard = quotaNumber(resource, raw);
      const used = quotaNumber(resource, quota.used?.[resource] ?? "0") ?? 0;
      // Nothing allowed and nothing taken (a quota that forbids load balancers): nothing to watch.
      if (hard === null || (hard === 0 && used === 0)) continue;
      const byClass = BY_CLASS.exec(resource);
      const known = QUOTAS[resource];
      rows.push({
        key: `${quota.name}/${resource}`,
        quota: quota.name,
        resource,
        family: byClass ? "storage" : (known?.family ?? "other"),
        // By class: after the totals, each class's size then its number of volumes.
        order: byClass ? (byClass[2] === "requests.storage" ? 2 : 3) : (known?.order ?? 2),
        storageClass: byClass?.[1],
        used,
        hard,
      });
    }
  }
  return rows.sort(
    (a, b) =>
      (a.storageClass ?? "").localeCompare(b.storageClass ?? "") ||
      a.order - b.order ||
      a.resource.localeCompare(b.resource),
  );
}

/** One resource: what the namespace takes of its quota, then what one run takes and what they all use now. */
function Resource({
  name,
  title,
  rows,
  runClasses = null,
  children,
}: {
  name: string;
  title: string;
  rows: QuotaRow[];
  runClasses?: Set<string> | null;
  children?: ReactNode;
}) {
  const { t } = useMessages();
  const totals = rows.filter((row) => !row.storageClass);
  const classes = [...new Set(rows.flatMap((row) => (row.storageClass ? [row.storageClass] : [])))];
  return (
    <section
      className={cn("space-y-3 border border-line p-3", classes.length > 0 && "lg:col-span-2")}
      data-testid={`capacity-resource-${name}`}
    >
      <h4 className="text-sm font-medium text-ink">{title}</h4>
      <div className={cn("space-y-3", classes.length > 0 && "lg:grid lg:grid-cols-3 lg:gap-x-8 lg:gap-y-4 lg:space-y-0")}>
        {totals.length > 0 && (
          <div className="space-y-2">
            {classes.length > 0 && (
              <h5 className="font-medium text-ink">{t("admin.capacity.quota.allClasses")}</h5>
            )}
            <ul className="space-y-2.5">
              {totals.map((row) => (
                <QuotaMeter key={row.key} row={row} />
              ))}
            </ul>
          </div>
        )}
        {classes.map((storageClass) => {
          // A class no run claims a volume on: full, it holds back no run, so it is no alarm.
          const foreign = runClasses !== null && !runClasses.has(storageClass);
          return (
            <div key={storageClass} className="space-y-2">
              <h5 className="font-medium text-ink" data-verbatim>
                {storageClass}
              </h5>
              <ul className="space-y-2.5">
                {rows
                  .filter((row) => row.storageClass === storageClass)
                  .map((row) => (
                    <QuotaMeter key={row.key} row={row} calm={foreign} />
                  ))}
              </ul>
              {runClasses !== null && (
                <p className="text-ink-muted">
                  {foreign ? t("admin.capacity.classOthers") : t("admin.capacity.classRuns")}
                </p>
              )}
            </div>
          );
        })}
      </div>
      {children && (
        <dl className={cn("space-y-1", rows.length > 0 && "border-t border-line pt-3")}>{children}</dl>
      )}
    </section>
  );
}

/** "Used of allowed" with a bar: amber from 80 %, red when full, unless it holds back no run (`calm`). */
function QuotaMeter({ row, calm = false }: { row: QuotaRow; calm?: boolean }) {
  const { t } = useMessages();
  const share = row.hard > 0 ? Math.min(100, Math.round((row.used / row.hard) * 100)) : 100;
  const known = QUOTAS[row.resource];
  const isVolumes = row.resource.endsWith("persistentvolumeclaims");
  const short = row.storageClass
    ? t(isVolumes ? "admin.capacity.quota.volumes" : "admin.capacity.quota.size")
    : known
      ? t(known.short)
      : row.resource;
  const full = row.storageClass
    ? t(isVolumes ? "admin.capacity.quota.classVolumes" : "admin.capacity.quota.classStorage", {
        storageClass: row.storageClass,
      })
    : known
      ? t(known.full)
      : row.resource;
  const said = t("admin.capacity.quota.value", formatQuotaUse(row.resource, row.used, row.hard));
  return (
    <li className="space-y-1" title={t("admin.capacity.quota.source", { quota: row.quota })}>
      <div className="flex justify-between gap-3">
        <span className="text-ink-muted">{short}</span>
        <span className="tabular-nums text-ink">{said}</span>
      </div>
      <div
        role="meter"
        aria-label={full}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={share}
        aria-valuetext={said}
        className="h-1.5 w-full overflow-hidden rounded-pill bg-surface-muted"
      >
        <div
          className={cn(
            "h-full",
            calm || share < 80 ? "bg-ink-muted" : share >= 100 ? "bg-failed" : "bg-warn",
          )}
          style={{ width: `${share}%` }}
        />
      </div>
    </li>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-ink-muted">{label}</dt>
      <dd className="text-sm font-medium tabular-nums text-ink">{value}</dd>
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

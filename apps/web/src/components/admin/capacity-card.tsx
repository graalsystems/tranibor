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

function Figure({ label, value, small }: { label: string; value: string; small?: boolean }) {
  return (
    <div>
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className={cn("font-medium tabular-nums", small ? "text-sm" : "text-lg")}>{value}</dd>
    </div>
  );
}

/** The executors' names as a person reads them; another executor keeps its own. */
const EXECUTORS: Record<string, MessageKey> = {
  agent_sandbox: "admin.capacity.executor.agent_sandbox",
  k8s_job: "admin.capacity.executor.k8s_job",
};

/** What a pod or a container takes of one resource, as a person reads it. */
function amount(name: "cpu" | "memory", of: { cpu?: string | null; memory?: string | null } | null | undefined): string {
  return name === "cpu" ? formatCores(cpuCores(of?.cpu)) : formatBytes(bytes(of?.memory));
}

const CONTAINER_COLUMNS = [
  ["cpu", "requests", "requestsCpu"],
  ["cpu", "limits", "limitsCpu"],
  ["memory", "requests", "requestsMemory"],
  ["memory", "limits", "limitsMemory"],
] as const;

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
  const storage = of("storage");
  const other = of("other");
  const label = EXECUTORS[report.executor];
  const slots = [
    ["agentSlots", cap(report.max_active)],
    ["share", cap(report.max_active_per_project)],
    ["jobSlots", cap(report.max_active_jobs)],
    ["warmPool", pool && t("admin.capacity.warmPoolValue", { ready: pool.ready ?? 0, desired: pool.desired ?? 0 })],
    ["usagePods", usage && String(usage.pods ?? 0)],
    ["isolation", shape && ([report.agent_isolation, shape.runtime_class].filter(Boolean).join(", ") || "—")],
  ] as const;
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
        {slots.map(
          ([name, value]) =>
            value && <Figure key={name} small label={t(`admin.capacity.${name}`)} value={value} />,
        )}
      </dl>
      {quotas.length > 0 && <p className="mb-2 text-xs text-ink-muted">{t("admin.capacity.quotaScope")}</p>}
      <div className="grid gap-3 text-xs lg:grid-cols-2" data-testid="capacity-resources">
        {(["cpu", "memory"] as const).map((name) => {
          const rows = of(name);
          if (rows.length === 0 && !shape && !usage) return null;
          return (
            <Resource key={name} name={name} title={t(`admin.capacity.resource.${name}`)} rows={rows}>
              {shape && (
                <>
                  <Setting label={t("admin.capacity.podRequests")} value={amount(name, shape.requests)} />
                  <Setting label={t("admin.capacity.podLimits")} value={amount(name, shape.limits)} />
                </>
              )}
              {usage && <Setting label={t("admin.capacity.usage")} value={amount(name, usage)} />}
            </Resource>
          );
        })}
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
                {CONTAINER_COLUMNS.map(([, , label]) => (
                  <TH key={label} align="right">
                    {t(`admin.capacity.quota.${label}`)}
                  </TH>
                ))}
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
                  {CONTAINER_COLUMNS.map(([name, side, label]) => (
                    <TD key={label} align="right">
                      {amount(name, container[side])}
                    </TD>
                  ))}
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

/** What a quota's resource bounds, in reading order: its family, then its message in its group and out of it. */
const QUOTAS = {
  "requests.cpu": ["cpu", "reserved", "requestsCpu"],
  "limits.cpu": ["cpu", "ceiling", "limitsCpu"],
  "requests.memory": ["memory", "reserved", "requestsMemory"],
  "limits.memory": ["memory", "ceiling", "limitsMemory"],
  "requests.storage": ["storage", "size", "storage"],
  persistentvolumeclaims: ["storage", "volumes", "volumes"],
  pods: ["other", "pods", "pods"],
  "services.loadbalancers": ["other", "loadBalancers", "loadBalancers"],
} as const;
const quotaNames = (resource: string) => (QUOTAS as Partial<Record<string, (typeof QUOTAS)[keyof typeof QUOTAS]>>)[resource];
const ORDER = Object.keys(QUOTAS);
/** Kubernetes has two spellings for some resources: `cpu` is `requests.cpu`, `count/pods` is `pods`. */
const canonical = (resource: string) => resource.replace(/^count\//, "").replace(/^(cpu|memory)$/, "requests.$1");
const BY_CLASS = /^(.+)\.storageclass\.storage\.k8s\.io\/(requests\.storage|persistentvolumeclaims)$/;

type QuotaRow = {
  key: string;
  quota: string;
  /** The resource's canonical name, without its storage class. */
  resource: string;
  family: Family;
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
      const name = byClass?.[2] ?? canonical(resource);
      rows.push({
        key: `${quota.name}/${resource}`,
        quota: quota.name,
        resource: name,
        family: quotaNames(name)?.[0] ?? "other",
        storageClass: byClass?.[1],
        used,
        hard,
      });
    }
  }
  return rows.sort(
    (a, b) =>
      (a.storageClass ?? "").localeCompare(b.storageClass ?? "") ||
      ORDER.indexOf(a.resource) - ORDER.indexOf(b.resource) ||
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
  // The totals first, then each storage class.
  const groups = [...new Set(rows.map((row) => row.storageClass))];
  const byClass = groups.some(Boolean);
  return (
    <section
      className={cn("space-y-3 border border-line p-3", byClass && "lg:col-span-2")}
      data-testid={`capacity-resource-${name}`}
    >
      <h4 className="text-sm font-medium text-ink">{title}</h4>
      <div className={cn("space-y-3", byClass && "lg:grid lg:grid-cols-3 lg:gap-x-8 lg:gap-y-4 lg:space-y-0")}>
        {groups.map((storageClass) => {
          // A class no run claims a volume on: full, it holds back no run, so it is no alarm.
          const foreign = Boolean(storageClass && runClasses && !runClasses.has(storageClass));
          return (
            <div key={storageClass ?? ""} className="space-y-2">
              {byClass && (
                <h5 className="font-medium text-ink" data-verbatim={storageClass ? true : undefined}>
                  {storageClass ?? t("admin.capacity.quota.allClasses")}
                </h5>
              )}
              <ul className="space-y-2.5">
                {rows
                  .filter((row) => row.storageClass === storageClass)
                  .map((row) => (
                    <QuotaMeter key={row.key} row={row} calm={foreign} />
                  ))}
              </ul>
              {foreign && <p className="text-ink-muted">{t("admin.capacity.classOthers")}</p>}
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
  const known = quotaNames(row.resource);
  const short = known ? t(`admin.capacity.quota.${known[1]}`) : row.resource;
  const full = row.storageClass
    ? t(row.resource === "requests.storage" ? "admin.capacity.quota.classStorage" : "admin.capacity.quota.classVolumes", {
        storageClass: row.storageClass,
      })
    : known
      ? t(`admin.capacity.quota.${known[2]}`)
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

function Setting({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="text-right tabular-nums text-ink">{value}</dd>
    </div>
  );
}

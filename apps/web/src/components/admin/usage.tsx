// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import {
  Alert,
  Badge,
  Card,
  Empty,
  ReadState,
  Select,
  Stat,
  TBody,
  TD,
  TH,
  THead,
  TR,
  Table,
  Tabs,
  buttonClasses,
  tabClasses,
  type Tone,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { counted } from "@/lib/counted";
import { usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { UsageFigures, UsageMonth, UsageReport } from "@/lib/types";
import { bornIn, figure, latestFirst, monthName, recordedSince, utcDay, utcInstant } from "@/lib/usage";

/** The windows the page offers; the API serves up to 36 months. */
const PERIODS = [12, 24, 36];
const DOORS = ["console", "embed", "cli", "editor", "code_session", "api", "mcp"] as const;
const ORIGINS = ["finding", "digest", "person", "automation", "derived", "other"] as const;
const ENDINGS = ["delivered", "declined", "cancelled"] as const;
/** A row whose name carries a badge is taller than its figures: they are read on one line. */
const MIDDLE = "[&_tbody_:is(td,th)]:align-middle";
const STATE_TONES: Record<UsageMonth["state"], Tone> = { open: "running", closing: "warn", closed: "neutral", unknown: "neutral" };

/**
 * An organisation's usage, month by month (ADR 0383): how many people were active and how many agents worked at
 * once at the peak. A platform administrator also reads every organisation. A month nobody recorded is said to be
 * so, never shown as zero.
 */
export function UsagePage({ platform, organisation }: { platform: boolean; organisation: string | null }) {
  const { org } = useSession();
  const { t } = useMessages();
  const [months, setMonths] = useState(PERIODS[0]!);
  // The same read the organisation's slug does: only a platform administrator is answered (403 otherwise).
  const instance = useQuery({ queryKey: ["platform-identity"], queryFn: () => api.platformIdentity(), retry: false });
  const report = useQuery({
    queryKey: ["usage", platform ? null : org, months],
    queryFn: async () => (platform ? api.platformUsage(months) : { organisations: [await api.orgUsage(org, months)] }),
    enabled: platform || !!org,
    retry: false,
  });
  if (!platform && !org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  const organisations = report.data?.organisations;
  const one = platform ? organisations?.find((line) => line.org === organisation) : organisations?.[0];
  const refused = report.error instanceof ApiError && report.error.status === 403;
  return (
    <div className="space-y-6" data-testid="usage">
      <p className="max-w-3xl text-sm text-ink-muted">{t("admin.usage.intro")}</p>
      {instance.data && (
        <Tabs aria-label={t("shell.nav.usage")}>
          <Tab href="/admin/usage" active={!platform}>
            {t("admin.usage.thisOrg")}
          </Tab>
          <Tab href="/admin/usage?scope=platform" active={platform}>
            {t("admin.usage.everyOrg")}
          </Tab>
        </Tabs>
      )}
      {refused ? (
        <Alert>{t(platform ? "admin.platform.onlyPlatformAdmin" : "admin.usage.forbidden")}</Alert>
      ) : (
        <>
          <div className="flex flex-wrap items-end justify-between gap-3">
            <label className="space-y-1 text-xs text-ink-muted">
              <span className="block">{t("admin.usage.period")}</span>
              <Select className="w-auto" value={months} onChange={(event) => setMonths(Number(event.target.value))}>
                {PERIODS.map((n) => (
                  <option key={n} value={n}>
                    {t("admin.usage.lastMonths", { n })}
                  </option>
                ))}
              </Select>
            </label>
            {/* The platform's file holds every organisation: it is offered beside the list, not beside one of them. */}
            {!(platform && organisation) && (
              <a
                className={buttonClasses("secondary", "sm")}
                href={platform ? api.platformUsageCsvUrl(months) : api.orgUsageCsvUrl(org, months)}
                download
              >
                <Download aria-hidden className="size-3.5" strokeWidth={1.75} />
                {t("admin.usage.csv")}
              </a>
            )}
          </div>
          <ReadState lecture={report} quoi={t("admin.usage.reading")} />
          {platform && organisation && (
            <Link href="/admin/usage?scope=platform" className="text-sm underline">
              {t("admin.usage.back")}
            </Link>
          )}
          {one ? (
            <Report key={one.org} report={one} titled={platform} />
          ) : (
            organisations &&
            (organisation || organisations.length === 0 ? (
              <Empty>{t("admin.usage.noOrg")}</Empty>
            ) : (
              <Organisations organisations={organisations} />
            ))
          )}
        </>
      )}
    </div>
  );
}

function Tab({ href, active, children }: { href: string; active: boolean; children: ReactNode }) {
  return (
    <Link href={href} aria-current={active ? "page" : undefined} className={tabClasses(active)}>
      {children}
    </Link>
  );
}

/** One organisation: the month so far and the last finished one, every month, then the detail of a chosen one. */
function Report({ report, titled }: { report: UsageReport; titled: boolean }) {
  const { t } = useMessages();
  const [chosen, setChosen] = useState<string | null>(null);
  const { recorded, unrecorded } = latestFirst(report.months);
  const [current, last] = [...report.months].reverse();
  const month = recorded.find((line) => line.month === chosen) ?? recorded[0];
  const born = bornIn(report.months);
  return (
    <div className="space-y-6">
      {titled && (
        <h2 className="text-lg font-semibold" data-verbatim>
          {report.name}
        </h2>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        {[current, last].map((line) => line && <Summary key={line.month} month={line} born={born} />)}
      </div>
      <Card title={t("admin.usage.byMonth")}>
        <Table className={MIDDLE} data-testid="usage-months">
          <FigureHeads first={t("admin.usage.month")} />
          <TBody>
            {recorded.map((line) => (
              <TR key={line.month} data-month={line.month}>
                <TH scope="row" className="font-normal text-ink">
                  {monthName(line.month)} <State month={line} quiet />
                </TH>
                <FigureCells month={line} />
              </TR>
            ))}
            {unrecorded && (
              <TR data-testid="usage-unrecorded">
                <TH scope="row" className="font-normal text-ink">
                  {unrecorded.from === unrecorded.to
                    ? monthName(unrecorded.from)
                    : `${monthName(unrecorded.from)} – ${monthName(unrecorded.to)}`}
                </TH>
                <TD colSpan={5} className="text-ink-muted">
                  {t(born ? "admin.usage.unborn" : "admin.usage.state.unknown")}
                </TD>
              </TR>
            )}
          </TBody>
        </Table>
      </Card>
      {month?.figures && (
        <section className="space-y-4" data-testid="usage-detail">
          <label className="flex flex-wrap items-center gap-3">
            <span className="text-sm font-semibold">{t("admin.usage.detail")}</span>
            <Select className="w-auto" value={month.month} onChange={(event) => setChosen(event.target.value)}>
              {recorded.map((line) => (
                <option key={line.month} value={line.month}>
                  {monthName(line.month)}
                </option>
              ))}
            </Select>
          </label>
          {month !== current && month !== last && <Notes month={month} />}
          <div className="grid gap-4 lg:grid-cols-2">
            <Doors figures={month.figures} />
            <Departments figures={month.figures} />
          </div>
          <Work figures={month.figures} />
        </section>
      )}
    </div>
  );
}

/** `quiet`: in a list, a final month goes without saying. */
function State({ month, quiet = false }: { month: UsageMonth; quiet?: boolean }) {
  const { t } = useMessages();
  return (
    <span className="inline-flex gap-1">
      {!(quiet && month.state === "closed") && (
        <Badge tone={STATE_TONES[month.state]}>{t(`admin.usage.state.${month.state}`)}</Badge>
      )}
      {month.people_partial && <Badge tone="warn">{t("admin.usage.partial")}</Badge>}
    </span>
  );
}

function Summary({ month, born }: { month: UsageMonth; born: boolean }) {
  const { t } = useMessages();
  const figures = month.figures;
  const bound = atMost(figures);
  return (
    <Card title={monthName(month.month)} action={figures && <State month={month} />} data-testid={`usage-${month.state}`}>
      {figures ? (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <Stat value={figure(figures.active_people ?? 0)} label={t("admin.usage.people")} />
            <Stat
              value={bound + figure(figures.peak_agents ?? 0)}
              label={t("admin.usage.peakLong")}
              hint={
                figures.peak_agents_at
                  ? t("admin.usage.reached", { when: utcInstant(figures.peak_agents_at) })
                  : t("admin.usage.noAgent")
              }
            />
            <Stat value={bound + figure(figures.agent_hours ?? 0)} label={t("admin.usage.hours")} />
            <Stat value={usd(figures.spend_usd ?? 0)} label={t("admin.usage.spend")} />
            {/* Counted apart, and shown beside the active people once there are some (S112-47). */}
            {!!figures.app_people && (
              <Stat value={figure(figures.app_people)} label={t("admin.usage.appPeople")} hint={t("admin.usage.appPeopleHint")} />
            )}
          </div>
          <Notes month={month} />
        </div>
      ) : (
        <p className="text-sm text-ink-muted">{t(born ? "admin.usage.unborn" : "admin.usage.unknownNote")}</p>
      )}
    </Card>
  );
}

/** What the figures of a month do not say by themselves: they still move, they miss days, they are a bound. */
function Notes({ month }: { month: UsageMonth }) {
  const { t } = useMessages();
  const since = recordedSince(month);
  const resumed = month.figures?.resumed_runs ?? 0;
  const notes = [
    month.state === "closing" && t("admin.usage.closingNote"),
    since && t(`admin.usage.since.${since}`, { date: utcDay(month.recorded_from!) }),
    resumed > 0 && counted(resumed, "admin.usage.boundOne", "admin.usage.boundMany"),
  ].filter(Boolean);
  if (notes.length === 0) return null;
  return (
    <ul className="space-y-1 text-xs text-ink-muted" data-testid="usage-notes">
      {notes.map((note) => (
        <li key={String(note)}>{note}</li>
      ))}
    </ul>
  );
}

function FigureHeads({ first }: { first: string }) {
  const { t } = useMessages();
  return (
    <THead>
      <TR>
        <TH scope="col">{first}</TH>
        <TH scope="col" align="right">{t("admin.usage.people")}</TH>
        <TH scope="col" align="right">{t("admin.usage.peak")}</TH>
        <TH scope="col">{t("admin.usage.peakAt")}</TH>
        <TH scope="col" align="right">{t("admin.usage.hours")}</TH>
        <TH scope="col" align="right">{t("admin.usage.spend")}</TH>
      </TR>
    </THead>
  );
}

/** The sign of an upper bound, when a run's wait for a person is counted as work. */
const atMost = (figures: UsageFigures | null | undefined) => ((figures?.resumed_runs ?? 0) > 0 ? "≤ " : "");

function FigureCells({ month, born = false }: { month: UsageMonth; born?: boolean }) {
  const { t } = useMessages();
  const figures = month.figures;
  if (!figures)
    return (
      <TD colSpan={5} className="text-ink-muted">
        {t(born ? "admin.usage.unborn" : "admin.usage.state.unknown")}
      </TD>
    );
  const bound = atMost(figures);
  return (
    <>
      <TD align="right">{figure(figures.active_people ?? 0)}</TD>
      <TD align="right">{bound + figure(figures.peak_agents ?? 0)}</TD>
      <TD className="whitespace-nowrap">{figures.peak_agents_at ? utcInstant(figures.peak_agents_at) : "—"}</TD>
      <TD align="right">{bound + figure(figures.agent_hours ?? 0)}</TD>
      <TD align="right">{usd(figures.spend_usd ?? 0)}</TD>
    </>
  );
}

/** Rows of people: a name, its share of the month's active people drawn as a bar, and the count. */
function People({ label, rows, of }: { label: string; rows: { key: string; name: ReactNode; people: number }[]; of: number }) {
  return (
    <table aria-label={label} className="w-full text-sm">
      <tbody>
        {rows.map((row) => (
          <tr key={row.key} className="border-t border-line first:border-t-0">
            <th scope="row" className="w-1/2 py-1.5 pr-3 text-left align-middle font-normal">
              {row.name}
            </th>
            <td className="py-1.5 align-middle" aria-hidden>
              <div className="h-2 rounded-sm bg-surface-muted">
                <div className="h-2 rounded-sm bg-agent" style={{ width: `${of ? (row.people / of) * 100 : 0}%` }} />
              </div>
            </td>
            <td className="w-16 py-1.5 pl-3 text-right align-middle tabular-nums">{figure(row.people)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Doors({ figures }: { figures: UsageFigures }) {
  const { t } = useMessages();
  const of = figures.active_people ?? 0;
  const rows = DOORS.map((door) => ({ key: door, name: t(`admin.usage.door.${door}`), people: figures.active_by_door?.[door] ?? 0 }));
  return (
    <Card title={t("admin.usage.doors")} data-testid="usage-doors">
      <People label={t("admin.usage.doors")} rows={rows} of={of} />
      <p className="mt-3 text-xs text-ink-muted">
        {counted(of, "admin.usage.doorsNoteOne", "admin.usage.doorsNoteMany")}
      </p>
    </Card>
  );
}

function Departments({ figures }: { figures: UsageFigures }) {
  const { t } = useMessages();
  const { minimum = 0, shown = [], other, other_withheld: withheld } = figures.departments ?? {};
  const rows = shown.map((line) => ({
    key: `department:${line.department ?? ""}`,
    name: line.department ? <span data-verbatim>{line.department}</span> : t("admin.usage.noDepartment"),
    people: line.people,
  }));
  if (other) rows.push({ key: "other", name: t("admin.usage.otherDepartments"), people: other });
  return (
    <Card title={t("admin.usage.departments")} data-testid="usage-departments">
      {rows.length === 0 && !withheld ? (
        <p className="text-sm text-ink-muted">{t("admin.usage.nobody")}</p>
      ) : (
        <>
          <People label={t("admin.usage.departments")} rows={rows} of={figures.active_people ?? 0} />
          <p className="mt-3 text-xs text-ink-muted">
            {t("admin.usage.departmentsNote", { n: minimum })}{" "}
            {withheld && <strong className="font-medium text-ink">{t("admin.usage.withheld", { n: minimum })}</strong>}
          </p>
        </>
      )}
    </Card>
  );
}

function Work({ figures }: { figures: UsageFigures }) {
  const { t } = useMessages();
  const cells = (origin: (typeof ORIGINS)[number]) => ENDINGS.map((ending) => figures.work?.[ending]?.[origin] ?? 0);
  const rows = ORIGINS.map((origin) => ({ origin, cells: cells(origin) }));
  return (
    <Card title={t("admin.usage.work")} data-testid="usage-work">
      <Table>
        <THead>
          <TR>
            <TH scope="col">{t("admin.usage.origin")}</TH>
            {ENDINGS.map((ending) => (
              <TH key={ending} scope="col" align="right">
                {t(`admin.usage.ending.${ending}`)}
              </TH>
            ))}
          </TR>
        </THead>
        <TBody>
          {rows.map((row) => (
            <TR key={row.origin}>
              <TH scope="row" className="font-normal text-ink">
                {t(`admin.usage.origin.${row.origin}`)}
              </TH>
              {row.cells.map((n, i) => (
                <TD key={ENDINGS[i]} align="right">
                  {figure(n)}
                </TD>
              ))}
            </TR>
          ))}
          <TR data-testid="usage-work-total">
            <TH scope="row" className="text-ink">
              {t("admin.usage.total")}
            </TH>
            {ENDINGS.map((ending, i) => (
              <TD key={ending} align="right" className="font-medium">
                {figure(rows.reduce((sum, row) => sum + row.cells[i]!, 0))}
              </TD>
            ))}
          </TR>
        </TBody>
      </Table>
    </Card>
  );
}

/** Every organisation in one chosen month. No total: people and peaks of two organisations do not add up. */
function Organisations({ organisations }: { organisations: UsageReport[] }) {
  const { t } = useMessages();
  const [chosen, setChosen] = useState<string | null>(null);
  const months = [...organisations[0]!.months].reverse().map((line) => line.month);
  const shown = chosen && months.includes(chosen) ? chosen : months[0]!;
  return (
    <Card
      title={t("admin.usage.everyOrg")}
      action={
        <Select aria-label={t("admin.usage.month")} className="w-auto" value={shown} onChange={(event) => setChosen(event.target.value)}>
          {months.map((month) => (
            <option key={month} value={month}>
              {monthName(month)}
            </option>
          ))}
        </Select>
      }
    >
      <Table className={MIDDLE} data-testid="usage-organisations">
        <FigureHeads first={t("admin.usage.organisation")} />
        <TBody>
          {organisations.map((line) => {
            const month = line.months.find((one) => one.month === shown);
            return (
              month && (
                <TR key={line.org}>
                  <TH scope="row" className="font-normal text-ink">
                    <Link href={`/admin/usage?scope=platform&org=${encodeURIComponent(line.org)}`} className="underline" data-verbatim>
                      {line.name}
                    </Link>{" "}
                    {month.figures && <State month={month} quiet />}
                  </TH>
                  <FigureCells month={month} born={bornIn(line.months)} />
                </TR>
              )
            );
          })}
        </TBody>
      </Table>
      <p className="mt-3 text-xs text-ink-muted">{t("admin.usage.noTotal")}</p>
    </Card>
  );
}

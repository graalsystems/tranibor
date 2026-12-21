// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { HeartPulse } from "lucide-react";
import { Badge, Card, Empty, ReadState, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { intlLocale, percent, usd } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { HealthDrift, ProjectHealthWeek } from "@/lib/types";

/** The weeks the card asks for; the API serves up to 26. */
export const HEALTH_WEEKS = 8;

const DRIFT_LABELS: Record<HealthDrift["metric"], MessageKey> = {
  not_delivered_share: "project.health.drift.notDelivered",
  cost_per_delivered_usd: "project.health.drift.cost",
  human_decisions_per_delivered: "project.health.drift.decisions",
};

/**
 * A project's health, week by week (ADR 0347): where its work items come from, how they end, what a
 * delivered one costs and how many decisions people take for it, and how many the platform took by a
 * `when` in their place. The API computes it from the platform's own records, for any workflow; the
 * card draws the window's totals, what drifts against the weeks before, and one row per week.
 */
export function ProjectHealthCard({ slug }: { slug: string }) {
  const { t } = useMessages();
  const report = useQuery({
    queryKey: ["project-health", slug, HEALTH_WEEKS],
    queryFn: () => api.projectHealth(slug, HEALTH_WEEKS),
  });
  const data = report.data;
  const weeks = data?.weeks ?? [];
  const overall = data?.overall;
  const empty =
    overall !== undefined &&
    !overall.born_total &&
    !ended(overall) &&
    !overall.open_at_end;
  const drifting = (data?.drift ?? []).filter((d) => d.drifting);
  return (
    <Card
      eyebrow={t("project.health.eyebrow")}
      title={t("project.health.title", { weeks: HEALTH_WEEKS })}
      icon={HeartPulse}
      hue={3}
    >
      {data === undefined || overall === undefined ? (
        <ReadState lecture={report} quoi={t("project.health.what")} />
      ) : empty ? (
        <Empty icon={HeartPulse} hue={3}>
          {t("project.health.empty")}
        </Empty>
      ) : (
        <div className="space-y-5" data-testid="project-health">
          {drifting.length > 0 && (
            <ul className="flex flex-wrap gap-2" aria-label={t("project.health.drifting")}>
              {drifting.map((d) => (
                <li key={d.metric}>
                  <Badge tone="warn">
                    {t(DRIFT_LABELS[d.metric], {
                      week: d.week,
                      change: percent(d.change ?? null),
                    })}
                  </Badge>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap gap-x-10 gap-y-4">
            <Stat
              value={percent(fromFindings(overall))}
              label={t("project.health.fromFindings")}
              hint={t("project.health.born", { count: overall.born_total ?? 0 })}
            />
            <Stat
              value={overall.ended?.delivered ?? 0}
              label={t("project.health.delivered")}
              hint={t("project.health.notDelivered", {
                share: percent(notDelivered(overall)),
              })}
            />
            <Stat
              value={usd(overall.cost_per_delivered_usd)}
              label={t("project.health.costPerDelivered")}
            />
            <Stat
              value={number(overall.human_decisions?.per_delivered)}
              label={t("project.health.decisionsPerDelivered")}
              hint={t("project.health.people", {
                people: overall.human_decisions?.people ?? 0,
                share: percent(overall.human_decisions?.top_person_share),
              })}
            />
            <Stat
              value={overall.platform_decisions ?? 0}
              label={t("project.health.byThePlatform")}
            />
            <Stat
              value={hours(overall.lead_time?.median_hours)}
              label={t("project.health.leadTime")}
            />
          </div>
          {/* Focusable, so that a keyboard can scroll the weeks when they are wider than the screen (axe: scrollable-region-focusable). */}
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scroller must be reachable by keyboard */}
          <div className="overflow-x-auto" tabIndex={0}>
            <table>
              <thead>
                <tr>
                  <th>{t("project.health.week")}</th>
                  <th className="text-right">{t("project.health.col.born")}</th>
                  <th className="text-right">
                    {t("project.health.col.delivered")}
                  </th>
                  <th className="text-right">
                    {t("project.health.col.notDelivered")}
                  </th>
                  <th className="text-right">{t("project.health.col.cost")}</th>
                  <th className="text-right">
                    {t("project.health.col.decisions")}
                  </th>
                  <th className="text-right">
                    {t("project.health.col.platform")}
                  </th>
                  <th className="text-right">
                    {t("project.health.col.leadTime")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {[...weeks].reverse().map((week) => (
                  <Row key={week.week} week={week} />
                ))}
              </tbody>
            </table>
          </div>
          {(data.withheld ?? 0) > 0 && (
            <p className="text-xs text-ink-muted">
              {t("project.health.withheld", { count: data.withheld ?? 0 })}
            </p>
          )}
        </div>
      )}
    </Card>
  );
}

function Row({ week }: { week: ProjectHealthWeek }) {
  const { t } = useMessages();
  const born = week.born_total ?? 0;
  const found = (week.born?.finding ?? 0) + (week.born?.digest ?? 0);
  const dropped = (week.ended?.declined ?? 0) + (week.ended?.cancelled ?? 0);
  return (
    <tr data-week={week.week}>
      <td className="whitespace-nowrap">
        {week.week}
        {week.complete === false && (
          <span className="ml-2 text-xs text-ink-muted">
            {t("project.health.inProgress")}
          </span>
        )}
      </td>
      <td className="text-right tabular-nums">
        {t("project.health.cell.born", { born, found })}
      </td>
      <td className="text-right tabular-nums">{week.ended?.delivered ?? 0}</td>
      <td className="text-right tabular-nums">{dropped}</td>
      <td className="text-right tabular-nums">
        {usd(week.cost_per_delivered_usd)}
      </td>
      <td className="text-right tabular-nums">
        {t("project.health.cell.decisions", {
          total: week.human_decisions?.total ?? 0,
          people: week.human_decisions?.people ?? 0,
        })}
      </td>
      <td className="text-right tabular-nums">
        {week.platform_decisions ?? 0}
      </td>
      <td className="text-right tabular-nums">
        {hours(week.lead_time?.median_hours)}
      </td>
    </tr>
  );
}

function ended(week: ProjectHealthWeek): number {
  return (
    (week.ended?.delivered ?? 0) +
    (week.ended?.declined ?? 0) +
    (week.ended?.cancelled ?? 0)
  );
}

function fromFindings(week: ProjectHealthWeek): number | null {
  const born = week.born_total ?? 0;
  if (!born) return null;
  return ((week.born?.finding ?? 0) + (week.born?.digest ?? 0)) / born;
}

function notDelivered(week: ProjectHealthWeek): number | null {
  const total = ended(week);
  if (!total) return null;
  return ((week.ended?.declined ?? 0) + (week.ended?.cancelled ?? 0)) / total;
}

function number(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return value.toLocaleString(intlLocale(), { maximumFractionDigits: 1 });
}

function hours(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${value.toLocaleString(intlLocale(), { maximumFractionDigits: 1 })} h`;
}

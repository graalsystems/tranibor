// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  Bot,
  Cable,
  CircleCheck,
  ClipboardCheck,
  Cog,
  Gauge,
  Globe,
  Hourglass,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { GROUP_HUES, useNavGroups } from "@/components/shell/navigation";
import { useMonth } from "@/components/spend/month";
import { Card, Empty, IconTile, ReadState } from "@/components/ui";
import { useRequests } from "@/lib/a-decider";
import { api, ApiError } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useOrgAdmin } from "@/lib/org-admin";
import { useSession } from "@/lib/session";
import { amount, money, orgCurrency } from "@/lib/spend";

/** What each section of the core is for, in a few words; an extension's section says it in its manifest. */
const ABOUT: Record<string, MessageKey> = {
  "/admin/settings": "admin.home.about.settings",
  "/admin/policy-ceiling": "admin.home.about.policyCeiling",
  "/costs": "admin.home.about.costs",
  "/admin/usage": "admin.home.about.usage",
  "/admin/members": "admin.home.about.members",
  "/admin/groups": "admin.home.about.groups",
  "/admin/identity": "admin.home.about.identity",
  "/admin/egress": "admin.home.about.egress",
  "/admin/outposts": "admin.home.about.outposts",
  "/admin/audit": "admin.home.about.audit",
  "/admin/models": "admin.home.about.models",
  "/admin/models/providers": "admin.home.about.providers",
  "/admin/data-classes": "admin.home.about.dataClasses",
  "/admin/remote-agents": "admin.home.about.remoteAgents",
  "/admin/ask": "admin.home.about.ask",
  "/admin/automations": "admin.home.about.automations",
  "/admin/spaces": "admin.home.about.spaces",
  "/admin/code-sessions": "admin.home.about.codeSessions",
  "/admin/artifacts": "admin.home.about.artifacts",
  "/admin/notifications": "admin.home.about.notifications",
  "/admin/apps": "admin.home.about.apps",
  "/admin/platform": "admin.home.about.platform",
  "/admin/data-retention": "admin.home.about.dataRetention",
  "/admin/github-app": "admin.home.about.githubApp",
  "/admin/edition": "admin.home.about.edition",
};

/** How often the runs' box reads again, as the Platform page's card does. */
const REFRESH_MS = 30_000;

const GRID = "grid gap-4 md:grid-cols-2 xl:grid-cols-3";

/** A read refused to this person: the box is not theirs, so it is left out rather than shown as an error. */
const refused = (error: unknown) =>
  error instanceof ApiError && error.status === 403;

/** The administration's hue (ADR 0120), which its pages' headers wear: the figures' boxes wear it too. */
const HUE = GROUP_HUES.configure;

/** A pictogram beside the words it repeats, on a line of a box: decorative, in the muted ink. */
const LINE_ICON = "size-4 shrink-0 text-ink-muted";

/**
 * The administration at a glance: three boxes of figures for who administers the organisation, then one box
 * of links per group of the sidebar, in its order and under its titles, so the two never disagree.
 *
 * Every box is headed by a pictogram and every section is listed with the one its sidebar entry wears (owner
 * request of 2026-12-24): a section is found by its drawing before its name is read, here as in the menu.
 */
export function AdminHome() {
  const { t } = useMessages();
  const admin = useOrgAdmin();
  const { groups } = useNavGroups("/admin");
  return (
    <div className="space-y-6">
      {admin && (
        <div className={GRID} data-testid="admin-figures">
          <TodoBox />
          <SpendBox />
          <RunsBox />
        </div>
      )}
      <div className={GRID} data-testid="admin-sections">
        {groups.map((group) => (
          <Card
            key={group.title}
            title={group.title}
            icon={group.icon}
            hue={group.hue}
          >
            <ul className="space-y-3">
              {group.entries
                .filter((entry) => entry.href !== "/admin")
                .map((entry) => (
                  // The link covers its row (`after:inset-0`): the pictogram and the line below open the section
                  // too, and the link's name stays the section's alone.
                  <li
                    key={entry.href}
                    className="relative flex items-start gap-2.5"
                    data-testid="admin-section"
                  >
                    <IconTile icon={entry.icon} />
                    <div className="min-w-0">
                      <Link
                        href={entry.href}
                        className="text-sm underline after:absolute after:inset-0"
                      >
                        {entry.label}
                      </Link>
                      {ABOUT[entry.href] && (
                        <p className="text-xs text-ink-muted">
                          {t(ABOUT[entry.href]!)}
                        </p>
                      )}
                    </div>
                  </li>
                ))}
            </ul>
          </Card>
        ))}
      </div>
    </div>
  );
}

/** What waits for an administrator, from the inbox's own reads, shared with its counter. */
function TodoBox() {
  const { org } = useSession();
  const { t } = useMessages();
  const requests = useRequests(org);
  const read = [requests.egress, requests.budgets];
  const failed = read.find((lecture) => lecture.error);
  // Not every deployment serves the MCP requests: like the inbox, the box does without them.
  const ready =
    read.every((lecture) => !lecture.isPending) && !requests.mcp.isPending;
  const lines: {
    label: string;
    icon: LucideIcon;
    href: string;
    n: number;
    more?: boolean;
  }[] = [
    {
      label: t("admin.home.egress"),
      icon: Globe,
      href: "/admin/egress",
      n: requests.canDecideEgress ? requests.egressRequests.length : 0,
    },
    {
      label: t("admin.home.mcp"),
      icon: Cable,
      href: "/inbox",
      n: requests.mcpRequests.length,
    },
    {
      label: t("admin.home.budgets"),
      icon: Gauge,
      href: "/inbox",
      n: requests.budgetAlerts.length,
      more: requests.budgets.hasNextPage,
    },
  ].filter((line) => line.n > 0);
  return (
    <Card
      title={t("admin.home.todo")}
      icon={ClipboardCheck}
      hue={HUE}
      data-testid="admin-todo"
    >
      {!ready && !failed && <Empty>…</Empty>}
      {failed && <ReadState lecture={failed} quoi={t("admin.home.reading")} />}
      {lines.length > 0 ? (
        <ul>
          {lines.map((line) => (
            <li
              key={line.label}
              className="border-t border-line first:border-t-0"
            >
              <Link
                href={line.href}
                className="flex items-center justify-between gap-3 py-2 text-sm no-underline hover:underline pointer-coarse:min-h-11"
              >
                <span className="flex min-w-0 items-center gap-2.5">
                  <line.icon aria-hidden className={LINE_ICON} strokeWidth={1.75} />
                  {line.label}
                </span>
                <span className="font-semibold tabular-nums text-primary-text">
                  {line.n}
                  {line.more && "+"}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        ready &&
        !failed && (
          <p className="flex items-center gap-2.5 text-sm text-ink-muted">
            <CircleCheck
              aria-hidden
              className="size-4 shrink-0 text-succeeded-ink"
              strokeWidth={1.75}
            />
            {t("admin.home.todoNone")}
          </p>
        )
      )}
    </Card>
  );
}

/** This month's spend, against the budget a person set when there is one, and its days as bars. */
function SpendBox() {
  const { org, orgs } = useSession();
  const { t } = useMessages();
  const currency = orgCurrency(orgs ?? [], org);
  // Fixed once per mount, as on the Spend page.
  const [now] = useState(() => new Date());
  const { report, month } = useMonth({ org, project: null }, currency, now);
  if (refused(report.error)) return null;
  const byDay = new Map(
    (month?.data.rows ?? []).map((row) => [row.key, amount(row, currency)]),
  );
  const prefix = now.toISOString().slice(0, 8);
  const days = Array.from({ length: now.getUTCDate() }, (_, i) => {
    const key = `${prefix}${String(i + 1).padStart(2, "0")}`;
    return { key, value: byDay.get(key) ?? 0 };
  });
  const max = Math.max(0, ...days.map((day) => day.value));
  return (
    <Card
      title={t("admin.home.spend")}
      icon={Wallet}
      hue={HUE}
      action={<BoxLink href="/costs">{t("admin.home.detail")}</BoxLink>}
      data-testid="admin-spend"
    >
      <ReadState lecture={report} quoi={t("admin.home.reading")} />
      {month && (
        <div className="space-y-3">
          <Figure value={money(month.forecast.spent, currency)}>
            {month.budget.kind === "set"
              ? t("admin.home.ofBudget", {
                  budget: money(month.budget.month, currency),
                })
              : month.budget.kind !== "reading" &&
                month.budget.kind !== "unknown" &&
                t("admin.home.noBudget")}
          </Figure>
          <div
            role="img"
            aria-label={t("admin.home.chart", { amount: money(max, currency) })}
            className="flex h-16 items-end gap-0.5 border-b border-line"
          >
            {days.map((day, i) => (
              <div
                key={day.key}
                className={
                  i === days.length - 1
                    ? "flex-1 bg-primary"
                    : "flex-1 bg-line-strong"
                }
                style={{ height: max ? `${(day.value / max) * 100}%` : 0 }}
              />
            ))}
          </div>
          <p className="text-right text-xs text-ink-muted">
            {t("admin.home.today")}
          </p>
        </div>
      )}
    </Card>
  );
}

/** The runs holding a slot and those waiting for one (ADR 0340), in what the person administers. */
function RunsBox() {
  const { t } = useMessages();
  const capacity = useQuery({
    queryKey: ["platform-capacity"],
    queryFn: () => api.platformCapacity(),
    refetchInterval: REFRESH_MS,
  });
  if (refused(capacity.error)) return null;
  const agents = capacity.data?.agents_running ?? 0;
  const jobs = capacity.data?.jobs_running ?? 0;
  return (
    <Card
      title={t("admin.home.runs")}
      icon={Activity}
      hue={HUE}
      action={
        <BoxLink href="/admin/platform">{t("admin.home.capacity")}</BoxLink>
      }
      data-testid="admin-runs"
    >
      <ReadState lecture={capacity} quoi={t("admin.home.reading")} />
      {capacity.data && (
        <div className="space-y-3">
          <Figure value={String(agents + jobs)}>
            {t("admin.home.running")}
          </Figure>
          <dl className="grid grid-cols-[1fr_auto] gap-y-2 border-t border-line pt-3 text-sm [&>dd]:tabular-nums [&>dt]:flex [&>dt]:items-center [&>dt]:gap-2.5">
            <dt>
              <Bot aria-hidden className={LINE_ICON} strokeWidth={1.75} />
              {t("admin.home.agents")}
            </dt>
            <dd>{agents}</dd>
            <dt>
              <Cog aria-hidden className={LINE_ICON} strokeWidth={1.75} />
              {t("admin.home.jobs")}
            </dt>
            <dd>{jobs}</dd>
            <dt>
              <Hourglass aria-hidden className={LINE_ICON} strokeWidth={1.75} />
              {t("admin.home.queued")}
            </dt>
            <dd>{capacity.data.queued ?? 0}</dd>
          </dl>
        </div>
      )}
    </Card>
  );
}

function Figure({ value, children }: { value: string; children?: ReactNode }) {
  return (
    <p className="flex flex-wrap items-baseline gap-x-2">
      <span className="text-3xl font-light tabular-nums">{value}</span>
      <span className="text-xs text-ink-muted">{children}</span>
    </p>
  );
}

function BoxLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="shrink-0 text-xs underline">
      {children}
    </Link>
  );
}

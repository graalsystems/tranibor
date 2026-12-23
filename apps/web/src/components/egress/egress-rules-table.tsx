// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { Fragment, useCallback } from "react";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { Badge, type Tone } from "@/components/ui";
import { boundsLine, familyLabel, hostLabel, readOrigin } from "@/lib/egress";
import { relative, shortDate, someOf } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { EgressRule, EgressUse } from "@/lib/types";

type Status = EgressRule["status"];

export function statusTone(status: Status): Tone {
  return status === "allowed"
    ? "ok"
    : status === "refused"
      ? "danger"
      : status === "requested"
        ? "warn"
        : "neutral";
}

/** A rule's status in the rendered locale (the API's word stays searchable). */
export function useStatusLabel(): (status: Status) => string {
  const { t } = useMessages();
  return useCallback(
    (status: Status) => {
      switch (status) {
        case "allowed":
          return t("admin.egress.status.allowed");
        case "requested":
          return t("admin.egress.status.requested");
        case "refused":
          return t("admin.egress.status.refused");
        default:
          return t("admin.egress.status.revoked");
      }
    },
    [t],
  );
}

/** A single port is said with the host (`host:8080`, nothing for 443); several are listed beside it. */
function hostCell(rule: EgressRule): string {
  return rule.ports.length > 1
    ? rule.host
    : hostLabel({ host: rule.host, port: rule.ports[0] ?? 443 });
}

/** Where a rule comes from, in words, linked to what asked for the host; the API's word is its title. */
export function RuleOrigin({ origin }: { origin?: string }) {
  const { label, href } = readOrigin(origin);
  return href ? (
    <Link href={href} title={origin} className="underline">
      {label}
    </Link>
  ) : (
    <span title={origin}>{label}</span>
  );
}

const USE_PAGE: Record<EgressUse["kind"], (ref: string) => string> = {
  connector: (ref) => `/connectors/installed/${encodeURIComponent(ref)}`,
  knowledge_source: (ref) => `/knowledge/${encodeURIComponent(ref)}`,
};

/** What names the host today, each linked to its page: `max` of them, the rest counted, all in the title. */
export function RuleUses({ uses, max = 2 }: { uses: EgressUse[]; max?: number }) {
  const { t } = useMessages();
  const shown = uses.slice(0, max);
  return (
    <span title={uses.map((use) => use.name).join(", ")}>
      {shown.map((use, at) => (
        <Fragment key={`${use.kind}:${use.ref}:${use.name}`}>
          {at > 0 && ", "}
          <Link href={USE_PAGE[use.kind](use.ref)} className="underline">
            {use.name}
          </Link>
        </Fragment>
      ))}
      {uses.length > shown.length &&
        ` ${t("admin.egress.moreUses", { count: uses.length - shown.length })}`}
    </span>
  );
}

/** When the host was last called; "none" always says since when it is known. */
export function LastCall({ rule }: { rule: EgressRule }) {
  const { t } = useMessages();
  if (rule.last_called_at)
    return <span title={shortDate(rule.last_called_at)}>{relative(rule.last_called_at)}</span>;
  if (rule.status !== "allowed" || !rule.calls_recorded_since) return "—";
  return (
    <span className="text-ink-muted" title={shortDate(rule.calls_recorded_since)}>
      {t("admin.egress.noCallSince", { when: relative(rule.calls_recorded_since) })}
    </span>
  );
}

/** What stops when these hosts are closed, for the confirmation; empty when nothing known names them. */
export function stopsWith(
  rules: readonly EgressRule[],
  t: (key: MessageKey, values?: Record<string, string>) => string,
): string {
  const names = [...new Set(rules.flatMap((rule) => (rule.uses ?? []).map((use) => use.name)))];
  return names.length === 0 ? "" : ` ${t("admin.egress.stops", { names: someOf(names, 5) })}`;
}

/**
 * The organisation's hosts as the console's list (OR-1204-16, ADR 0265): searched on the host, the
 * families, the origin, the reason and who decided; paged; a row opens the rule's page; ticked allowed
 * hosts are revoked together after a confirmation; Create opens `/admin/egress/new`. The status has a
 * column only when a rule is closed, by a decision or by the organisation's own bounds.
 */
export function EgressRulesTable({
  rules,
  canDecide,
  onRevoke,
}: {
  rules: readonly EgressRule[];
  canDecide: boolean;
  onRevoke: (rules: EgressRule[]) => Promise<void>;
}) {
  const { t } = useMessages();
  const statusLabel = useStatusLabel();
  const allowed = (rows: EgressRule[]) =>
    rows.filter((r) => r.status === "allowed");
  // Every host allowed is the usual list: a column saying so on each row says nothing.
  const mixed = rules.some(
    (rule) => rule.status !== "allowed" || rule.refused_by_bounds,
  );
  const columns: DataColumn<EgressRule>[] = [
    {
      key: "host",
      header: t("admin.egress.host"),
      cell: (rule) => (
        <span>
          <span data-verbatim>{hostCell(rule)}</span>
          {rule.ports.length > 1 ? (
            <span className="text-xs font-normal text-ink-muted">
              {" "}
              {t("admin.egress.ports", { ports: rule.ports.join(", ") })}
            </span>
          ) : null}
        </span>
      ),
      sortValue: (rule) => rule.host,
    },
    {
      key: "used_by",
      header: t("admin.egress.calledBy"),
      className: "lg:whitespace-nowrap",
      cell: (rule) => rule.used_by.map((f) => familyLabel(f)).join(", "),
      sortValue: (rule) => rule.used_by.join(","),
    },
    ...(mixed
      ? [
          {
            key: "status",
            header: t("admin.egress.status"),
            cell: (rule: EgressRule) => {
              // Allowed here, refused by the settings: every call is refused, so the badge says that.
              const bounds = boundsLine(rule);
              return bounds ? (
                <span title={bounds}>
                  <Badge tone="danger">{t("admin.egress.closedByBounds")}</Badge>
                </span>
              ) : (
                <Badge tone={statusTone(rule.status)}>
                  {statusLabel(rule.status)}
                </Badge>
              );
            },
            sortValue: (rule: EgressRule) =>
              rule.refused_by_bounds ? "" : rule.status,
          },
        ]
      : []),
    {
      key: "origin",
      // Whoever decides reads what names the host today; the API gives the others its origin only.
      header: t(canDecide ? "admin.egress.usedBy" : "admin.egress.origin"),
      cell: (rule) => (
        <span className="text-xs">
          {rule.unused && <span className="text-warn">{t("admin.egress.unused")} · </span>}
          {rule.uses?.length ? (
            <RuleUses uses={rule.uses} />
          ) : (
            // Muted under "Used by": it says who asked for the host, not who calls it.
            <span className={canDecide ? "text-ink-muted" : undefined}>
              <RuleOrigin origin={rule.origin} />
            </span>
          )}
        </span>
      ),
      // The hosts nothing names come first: they are the ones to look at.
      sortValue: (rule) => (rule.unused ? "" : (rule.uses?.[0]?.name ?? readOrigin(rule.origin).label)),
    },
    ...(canDecide
      ? [
          {
            key: "last-call",
            header: t("admin.egress.lastCall"),
            className: "lg:whitespace-nowrap",
            cell: (rule: EgressRule) => (
              <span className="text-xs">
                <LastCall rule={rule} />
              </span>
            ),
            // Ascending, the hosts nobody calls come first, the longest silence before the others.
            sortValue: (rule: EgressRule) => rule.last_called_at ?? "",
          },
        ]
      : []),
    {
      key: "decided",
      header: t("admin.egress.decided"),
      className: "lg:whitespace-nowrap",
      cell: (rule) => (
        <span className="text-xs">
          {rule.decided_by
            ? `${rule.decided_by} ${rule.decided_at ? relative(rule.decided_at) : ""}`
            : ""}
        </span>
      ),
      sortValue: (rule) => rule.decided_at ?? "",
    },
  ];
  const bulkActions: BulkAction<EgressRule>[] = canDecide
    ? [
        {
          key: "revoke",
          label: t("admin.egress.revoke"),
          tone: "danger",
          disabled: (rows) => allowed(rows).length === 0,
          confirm: (rows) => {
            const open = allowed(rows);
            const question =
              open.length === 1
                ? t("admin.egress.revokeConfirmOne", { host: open[0]!.host })
                : t("admin.egress.revokeConfirmMany", { count: open.length });
            return question + stopsWith(open, t);
          },
          run: (rows) => onRevoke(allowed(rows)),
        },
      ]
    : [];
  return (
    <div data-testid="egress-rules">
      <DataTable
        rows={rules}
        columns={columns}
        rowKey={(rule) => rule.id}
        searchText={(rule) =>
          [
            rule.host,
            rule.used_by.join(" "),
            rule.used_by.map((f) => familyLabel(f)).join(" "),
            rule.status,
            statusLabel(rule.status),
            rule.origin,
            readOrigin(rule.origin).label,
            rule.reason ?? "",
            ...(rule.uses ?? []).map((use) => use.name),
            rule.unused ? t("admin.egress.unused") : "",
            rule.decided_by ?? "",
            rule.requested_by ?? "",
          ].join(" ")
        }
        searchPlaceholder={t("admin.egress.search")}
        rowHref={(rule) => `/admin/egress/${encodeURIComponent(rule.id)}`}
        bulkActions={bulkActions}
        createHref="/admin/egress/new"
        createLabel={t("admin.egress.add")}
        empty={t("admin.egress.noRule")}
        caption={t("admin.egress.rules")}
        initialSort={{ key: "host", direction: "asc" }}
      />
    </div>
  );
}

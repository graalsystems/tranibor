// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useCallback } from "react";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { Badge, type Tone } from "@/components/ui";
import { boundsLine, familyLabel, hostLabel, readOrigin } from "@/lib/egress";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { EgressRule } from "@/lib/types";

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
      header: t("admin.egress.origin"),
      cell: (rule) => (
        <span className="text-xs">
          <RuleOrigin origin={rule.origin} />
        </span>
      ),
      sortValue: (rule) => readOrigin(rule.origin).label,
    },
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
            return open.length === 1
              ? t("admin.egress.revokeConfirmOne", { host: open[0]!.host })
              : t("admin.egress.revokeConfirmMany", { count: open.length });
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

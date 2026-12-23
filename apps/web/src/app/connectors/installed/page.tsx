// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";
import { richMessage } from "@/components/admin/rich-message";
import { useHostsLeftOpen } from "@/components/connectors/connector-hosts";
import { Confirmation } from "@/components/confirmed-gesture";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { Glossary } from "@/components/glossary";
import { OrgPageHeader } from "@/components/org-page-header";
import { DeliveryTools } from "@/components/org-connectors";
import { Badge, Disclosure, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { kindLabel } from "@/lib/connector-kinds";
import { discoverySummary } from "@/lib/discovery";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import {
  allOrgConnectors,
  authModeLabel,
  availabilityLabel,
  connectorTitle,
  installedConnectorHref,
  legacyTarget,
  operationCount,
  searchTextOf,
} from "@/lib/installed-connectors";
import { useSession } from "@/lib/session";
import type { OrgConnector } from "@/lib/types";

const NO_SEARCH = () => "";
const subscribeToLocation = (notify: () => void) => {
  window.addEventListener("popstate", notify);
  return () => window.removeEventListener("popstate", notify);
};

/**
 * The connectors the organisation installed (ADR 0034), as one table (ADR 0265, OR-1204-22): its MCP
 * servers and its business systems, each row with what it is for, its version, its tools, which projects
 * reach it and when it was installed. A row opens the connector's own page, where its settings, its
 * secrets and every tool's policy are. Only the organisation's administrator installs or removes one: the
 * API refuses anyone else, with its reason.
 */
export default function OrgConnectorsPage() {
  const { org } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const search = useSyncExternalStore(
    subscribeToLocation,
    () => window.location.search,
    NO_SEARCH,
  );
  const legacy = legacyTarget(search);
  useEffect(() => {
    if (legacy) router.replace(legacy);
  }, [legacy, router]);
  const connectors = useQuery({
    queryKey: ["org-connectors", org, "all"],
    queryFn: () => allOrgConnectors(org),
  });
  const [removing, setRemoving] = useState<OrgConnector[] | null>(null);
  const [outcome, setOutcome] = useState<string | null>(null);
  const [deliveryOpen, setDeliveryOpen] = useState(false);
  const columns: DataColumn<OrgConnector>[] = [
    {
      key: "name",
      header: t("admin.connectors.table.name"),
      cell: (row) => (
        <span className="flex flex-col">
          <span data-verbatim>{connectorTitle(row)}</span>
          {connectorTitle(row) !== row.name && (
            <span className="font-mono text-xs font-normal text-ink-muted" data-verbatim>
              {row.name}
            </span>
          )}
        </span>
      ),
      sortValue: (row) => connectorTitle(row),
    },
    {
      key: "description",
      header: t("admin.connectors.table.description"),
      cell: (row) =>
        row.description ? (
          <span
            className="line-clamp-2 max-w-md text-ink-muted"
            title={row.description}
            data-verbatim
          >
            {row.description}
          </span>
        ) : (
          <span className="text-ink-subtle">—</span>
        ),
    },
    {
      key: "kind",
      header: t("admin.connectors.table.kind"),
      cell: (row) => <Badge tone="neutral">{kindLabel(row.kind)}</Badge>,
      sortValue: (row) => kindLabel(row.kind),
    },
    {
      key: "version",
      header: t("admin.connectors.table.version"),
      cell: (row) => row.version ?? <span className="text-ink-subtle">—</span>,
      sortValue: (row) => row.version,
    },
    {
      key: "tools",
      header: t("admin.connectors.table.tools"),
      cell: (row) => operationCount(row),
      sortValue: (row) => operationCount(row),
      align: "right",
    },
    {
      key: "auth",
      header: t("admin.connectors.table.auth"),
      cell: (row) => (
        <span className="text-xs">{authModeLabel(row, t)}</span>
      ),
      sortValue: (row) => authModeLabel(row, t),
    },
    {
      key: "availability",
      header: t("admin.connectors.table.availability"),
      cell: (row) => (
        <span className="text-xs" title={(row.enabled_projects ?? []).join(", ") || undefined}>
          {availabilityLabel(row, t)}
        </span>
      ),
      sortValue: (row) => availabilityLabel(row, t),
    },
    {
      key: "installed",
      header: t("admin.connectors.table.installed"),
      cell: (row) => (
        <span className="text-xs" title={row.created_by ?? undefined}>
          {shortDate(row.created_at)}
        </span>
      ),
      sortValue: (row) => row.created_at,
    },
  ];
  const hosts = useHostsLeftOpen(org, (removing ?? []).map((row) => row.name));
  const bulkActions: BulkAction<OrgConnector>[] = [
    {
      key: "discover",
      label: t("admin.connectors.table.discover"),
      // Only an MCP server lists its tools: a business system's type declares its operations.
      disabled: (rows) => rows.some((row) => row.kind !== "mcp"),
      run: async (rows) => {
        const lines: string[] = [];
        for (const row of rows) {
          try {
            lines.push(
              `${row.name}: ${discoverySummary(await api.discoverConnectorOperations(org, row.name))}`,
            );
          } catch (cause) {
            lines.push(
              `${row.name}: ${cause instanceof Error ? cause.message : t("admin.connectors.discoveryFailed")}`,
            );
          }
        }
        setOutcome(lines.join(" · "));
        await client.invalidateQueries({ queryKey: ["org-connectors", org] });
      },
    },
    {
      key: "uninstall",
      label: t("admin.connectors.table.uninstall"),
      tone: "danger",
      // A plugin's server goes with its plugin (the API refuses it here with a 409).
      disabled: (rows) => rows.some((row) => row.server),
      run: (rows) => {
        setOutcome(null);
        setRemoving(rows);
      },
    },
  ];
  return (
    <div className="space-y-5">
      <OrgPageHeader title={t("admin.connectors.title")} />
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("admin.connectors.intro")}{" "}
        <Link href="/connectors/mcp-servers" className="underline">
          {t("admin.connectors.browseMcp")}
        </Link>
        {" · "}
        <Link href="/connectors/types" className="underline">
          {t("admin.connectors.browseTypes")}
        </Link>
      </p>
      {removing && (
        <Confirmation
          question={
            <>
              {richMessage(
                removing.length === 1
                  ? t("admin.connectors.table.uninstallOne")
                  : t("admin.connectors.table.uninstallMany", {
                      count: removing.length,
                    }),
                {
                  name: (
                    <strong data-verbatim>
                      {removing.map((row) => row.name).join(", ")}
                    </strong>
                  ),
                },
              )}
              {hosts.choice}
            </>
          }
          confirmer={t("admin.connectors.table.uninstall")}
          action={async () => {
            for (const row of removing) await api.deleteOrgConnector(org, row.name);
            await hosts.afterwards();
          }}
          onDone={() => {
            setRemoving(null);
            void client.invalidateQueries({ queryKey: ["org-connectors", org] });
            void client.invalidateQueries({ queryKey: ["mcp-catalogue", org] });
          }}
          onAnnuler={() => setRemoving(null)}
        />
      )}
      {outcome && (
        <p className="max-w-3xl text-sm" role="status" data-testid="bulk-outcome">
          {outcome}
        </p>
      )}
      {connectors.error ? (
        <ErrorNote>{String(connectors.error)}</ErrorNote>
      ) : !connectors.data ? (
        <p className="text-sm text-ink-muted">{t("admin.common.reading")}</p>
      ) : (
        <DataTable
          rows={connectors.data}
          columns={columns}
          rowKey={(row) => row.name}
          searchText={searchTextOf}
          searchPlaceholder={t("admin.connectors.table.search")}
          rowHref={(row) => installedConnectorHref(row.name)}
          bulkActions={bulkActions}
          createHref="/connectors/installed/new"
          createLabel={t("admin.connectors.table.create")}
          caption={t("admin.connectors.title")}
          empty={t("admin.connectors.table.empty")}
          initialSort={{ key: "name", direction: "asc" }}
        />
      )}
      <Glossary ici="connectors" />
      {/* Each project's delivery tools are read one project at a time: only once asked for. */}
      <Disclosure
        title={t("partsB.orgConnectors.title")}
        open={deliveryOpen}
        onToggle={setDeliveryOpen}
      >
        {deliveryOpen && <DeliveryTools org={org} framed={false} />}
      </Disclosure>
    </div>
  );
}

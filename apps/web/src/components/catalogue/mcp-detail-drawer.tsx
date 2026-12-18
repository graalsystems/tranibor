// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";
import { InstallDrawer } from "@/components/catalogue/install-drawer";
import { VendorLogo } from "@/components/catalogue/vendor-logo";
import { OperationsPanel } from "@/components/connectors/operations-panel";
import { rich } from "@/components/assistants/rich";
import { Badge, Button, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { projectsLabel } from "@/lib/catalogue";
import { someOf } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import {
  authLabel,
  hostOf,
  routesOf,
  settingsOf,
  signsInPerPerson,
  whyNot,
} from "@/lib/mcp-catalogue";
import type { ConnectorEnablement, McpCatalogueEntry } from "@/lib/types";

/** Where an installed server is on, as the caller sees it. */
export function where(item: ConnectorEnablement, t: Translate): string {
  if (item.availability === "all_projects")
    return t("assistants.library.onEvery");
  if (item.enabled_projects.length === 0) return t("assistants.library.onNone");
  return t("assistants.library.onIn", {
    projects: someOf(item.enabled_projects),
  });
}

/**
 * What a card leaves out (ADR 0065): the description in full, who publishes the server, its licence, the host it
 * calls, how it is reached and signed in to, the projects it is on in and, once installed, its tools with their
 * read or write nature: the connector's own tools panel for an administrator, a list for anyone else. The actions
 * are the card's (install, connect) plus the per-project switches.
 */
export function McpDetailDrawer({
  org,
  entry,
  onClose,
  canRequest,
  requested,
  onRequest,
  onInstall,
  onProjects,
}: {
  org: string;
  entry: McpCatalogueEntry;
  onClose: () => void;
  /** The caller cannot install: they ask an administrator to (ADR 0267). */
  canRequest: boolean;
  requested: boolean;
  onRequest: () => void;
  onInstall: () => void;
  onProjects: (enablement: ConnectorEnablement) => void;
}) {
  const { t } = useMessages();
  const why = whyNot(entry);
  const host = hostOf(entry);
  const routes = routesOf(entry);
  const installedAs = entry.installed_as ?? [];
  const enablement = entry.enablement ?? [];
  const selected = enablement.filter(
    (item) => item.availability === "selected_projects",
  );
  const rows: [string, ReactNode][] = [
    [
      t("assistants.mcp.detail.publisher"),
      <span key="publisher" className="inline-flex flex-wrap items-center gap-1.5">
        <span data-verbatim>{entry.publisher}</span>
        {entry.official && <Badge tone="ok">{t("assistants.mcp.official")}</Badge>}
        {entry.origin === "site" && (
          <Badge tone="accent">{t("assistants.mcp.yourOrg")}</Badge>
        )}
        {entry.reference && (
          <Badge tone="neutral">{t("assistants.mcp.reference")}</Badge>
        )}
      </span>,
    ],
  ];
  if (entry.licence)
    rows.push([
      t("assistants.mcp.detail.licence"),
      <span key="licence" data-verbatim>{entry.licence}</span>,
    ]);
  if (host)
    rows.push([
      t("assistants.mcp.detail.host"),
      <span key="host" className={entry.egress === "undeclared" ? "text-waiting-ink" : undefined}>
        <code>{host}</code>{" "}
        {entry.egress === "open"
          ? t("assistants.mcp.detail.hostOpen")
          : entry.egress === "undeclared"
            ? t("assistants.mcp.detail.hostUndeclared")
            : null}
      </span>,
    ]);
  rows.push([
    t("assistants.mcp.detail.transport"),
    entry.transport === "remote"
      ? t("assistants.mcp.hosted")
      : t("assistants.mcp.local"),
  ]);
  const asked = settingsOf(entry);
  if (asked.length > 0)
    rows.push([
      t("assistants.mcp.detail.settings"),
      <span key="settings" data-verbatim data-testid="mcp-detail-settings">
        {asked.map((setting) => setting.title).join(", ")}
      </span>,
    ]);
  rows.push([
    t("assistants.mcp.detail.auth"),
    signsInPerPerson(entry)
      ? t("assistants.mcp.perPerson")
      : authLabel(entry.auth),
  ]);
  if (routes.length === 1 && routes[0] === "gateway")
    rows.push([t("assistants.mcp.detail.route"), t("assistants.mcp.gateway")]);
  rows.push([
    t("assistants.mcp.detail.projects"),
    enablement.length === 0 ? (
      t("assistants.mcp.detail.notInstalled")
    ) : (
      <ul key="projects" className="space-y-0.5">
        {enablement.map((item) => (
          <li key={item.connector} data-testid={`enablement-${item.connector}`}>
            {rich(
              t("assistants.library.installedAs", { where: where(item, t) }),
              { connector: <strong data-verbatim>{item.connector}</strong> },
            )}
          </li>
        ))}
      </ul>
    ),
  ]);
  return (
    <InstallDrawer
      wide
      verb={t("assistants.mcp.detail.verb")}
      title={entry.title}
      onClose={onClose}
    >
      <div className="space-y-4 text-sm" data-testid="mcp-detail">
        <div className="flex items-start gap-3">
          <VendorLogo name={entry.title} src={entry.icon_url} size={48} />
          <p className="text-ink-muted" data-verbatim>
            {entry.description}
          </p>
        </div>
        {entry.reference && (
          <p className="text-xs text-ink-muted">
            {t("assistants.mcp.unnecessary")}
          </p>
        )}
        {/* The day the catalogue's recorder last saw the hosted server answer an unauthenticated `initialize`. */}
        {entry.probed_at && (
          <p className="text-xs text-ink-muted" data-testid="mcp-probed-at">
            {t("assistants.mcp.detail.probedOn", { date: entry.probed_at })}
          </p>
        )}
        <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-2 text-xs">
          {rows.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-ink-muted">{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
        <div className="flex flex-wrap items-center gap-2">
          {canRequest && entry.state !== "installed" ? (
            <Button
              tone="accent"
              size="sm"
              disabled={requested}
              onClick={onRequest}
            >
              {requested
                ? t("assistants.mcp.request.requested")
                : t("assistants.mcp.request.action")}
            </Button>
          ) : !canRequest ? (
            <Button
              tone="accent"
              size="sm"
              disabled={!entry.can.install || why !== null}
              aria-describedby={why ? `why-${entry.id}` : undefined}
              onClick={onInstall}
            >
              {entry.state === "installed"
                ? t("assistants.mcp.installAgain")
                : t("assistants.library.install")}
            </Button>
          ) : null}
          {/* Each person connects their own account to a server installed for per-person sign-in (ADR 0261). */}
          {signsInPerPerson(entry) &&
            routes.includes("direct") &&
            installedAs.map((name) => (
              <Link
                key={`connect-${name}`}
                href={`/me/connected-accounts/${encodeURIComponent(name)}/connect?org=${encodeURIComponent(org)}`}
                className="text-sm underline"
                data-testid={`connect-${name}`}
              >
                {installedAs.length > 1
                  ? t("assistants.mcp.connectNamed", { name })
                  : t("assistants.mcp.connect")}
              </Link>
            ))}
          {entry.can.enable_projects.length > 0 &&
            selected.map((item) => (
              <Button
                key={item.connector}
                size="sm"
                onClick={() => onProjects(item)}
              >
                {projectsLabel(item.connector, selected.length)}
              </Button>
            ))}
        </div>
        {why && !canRequest && (
          <p id={`why-${entry.id}`} className="text-xs text-ink-muted">
            {why}
          </p>
        )}
        {installedAs.map((name) => (
          <InstalledTools
            key={name}
            org={org}
            name={name}
            admin={entry.can.install}
          />
        ))}
      </div>
    </InstallDrawer>
  );
}

/**
 * The tools of one installed connector, read from the connector itself (the same read its own page makes):
 * the tools panel of the installed connectors for an administrator, who opens and closes them, and the list of
 * names with their nature (read or write) for anyone else.
 */
function InstalledTools({
  org,
  name,
  admin,
}: {
  org: string;
  name: string;
  admin: boolean;
}) {
  const { t } = useMessages();
  const connector = useQuery({
    queryKey: ["org-connectors", org, "one", name],
    queryFn: () => api.orgConnector(org, name),
    retry: false,
  });
  const operations = connector.data?.operations ?? [];
  return (
    <section
      aria-label={t("assistants.mcp.detail.toolsOf", { name })}
      className="space-y-2 border-t border-line pt-3"
      data-testid={`tools-${name}`}
    >
      <h3 className="text-sm font-semibold text-ink">
        {t("assistants.mcp.detail.tools")} <span data-verbatim>({name})</span>
      </h3>
      {connector.isPending ? (
        <p className="text-xs text-ink-muted" role="status">
          {t("assistants.mcp.detail.toolsReading", { name })}
        </p>
      ) : connector.isError ? (
        <ErrorNote>
          {t("assistants.mcp.detail.toolsUnreadable", {
            name,
            message: connector.error.message,
          })}
        </ErrorNote>
      ) : operations.length === 0 ? (
        <p className="text-xs text-ink-muted">
          {t("assistants.mcp.detail.noTools", { name })}
        </p>
      ) : admin ? (
        <OperationsPanel org={org} connector={name} operations={operations} />
      ) : (
        <>
          <ul className="space-y-0.5 text-sm">
            {operations.map((operation) => (
              <li
                key={operation.name}
                className="flex flex-wrap items-center gap-2"
              >
                <code className="font-mono text-xs">{operation.name}</code>
                <Badge tone={operation.access === "write" ? "warn" : "neutral"}>
                  {operation.access}
                </Badge>
              </li>
            ))}
          </ul>
          <p className="text-xs text-ink-muted">
            {t("assistants.mcp.detail.readOnlyNote")}
          </p>
        </>
      )}
    </section>
  );
}

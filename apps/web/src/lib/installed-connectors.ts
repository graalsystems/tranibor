// SPDX-License-Identifier: Apache-2.0
import { api } from "@/lib/api";
import type { MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import type { OrgConnector } from "@/lib/types";

/** The sign-in modes the API names (`ConnectorAuthMode`, OR-1204-22), each with its words. */
export const AUTH_MODE_LABEL: Record<NonNullable<OrgConnector["auth_mode"]>, MessageKey> = {
  none: "admin.connectors.auth.none",
  token: "admin.connectors.auth.token",
  basic: "admin.connectors.auth.basic",
  oauth_client_credentials: "admin.connectors.auth.oauthClientCredentials",
  oauth_per_person: "admin.connectors.auth.oauthPerPerson",
  identity_exchange: "admin.connectors.auth.identityExchange",
  gateway: "admin.connectors.auth.gateway",
  outpost: "admin.connectors.auth.outpost",
  platform: "admin.connectors.auth.platform",
};

export function authModeLabel(connector: Pick<OrgConnector, "auth_mode">, t: Translate): string {
  return t(AUTH_MODE_LABEL[connector.auth_mode ?? "none"]);
}

/** "All projects", or "Selected projects" — the column of the installed table. */
export function availabilityLabel(connector: Pick<OrgConnector, "availability">, t: Translate): string {
  return connector.availability === "selected_projects"
    ? t("admin.connectors.selectedProjects")
    : t("admin.connectors.everyProject");
}

/** An installed connector's own page (OR-1204-22). */
export function installedConnectorHref(name: string): string {
  return `/connectors/installed/${encodeURIComponent(name)}`;
}

/** The name people read of a connector (ADR 0292): the organisation's, its server's, else its technical name. */
export function connectorTitle(connector: Pick<OrgConnector, "name" | "title">): string {
  return connector.title || connector.name;
}

/** The text a row of the installed table is found by: its name, type, kind, description and version. */
export function searchTextOf(connector: OrgConnector): string {
  return [
    connector.name,
    connector.title ?? "",
    connector.type,
    connector.kind,
    connector.description ?? "",
    connector.version ?? "",
    connector.server?.plugin ?? "",
  ].join(" ");
}

/** The tools (or operations) a connector has, counted even in a list that leaves them out. */
export function operationCount(connector: OrgConnector): number {
  return connector.operation_count ?? connector.operations?.length ?? 0;
}

/** At most this many pages are read: 2,000 connectors, far beyond any organisation's. */
const MAX_PAGES = 10;

/**
 * Every connector of the organisation, without their operations (`summary`): the table searches,
 * sorts and pages them in the browser (ADR 0265), so it reads them all, page after page.
 */
export async function allOrgConnectors(org: string): Promise<OrgConnector[]> {
  const rows: OrgConnector[] = [];
  let cursor: string | undefined;
  for (let page = 0; page < MAX_PAGES; page += 1) {
    const read = await api.orgConnectors(org, { summary: true, cursor, limit: 200 });
    rows.push(...read.items);
    if (!read.meta.has_more || !read.meta.next_cursor) break;
    cursor = read.meta.next_cursor;
  }
  return rows;
}

/**
 * Where a link written for the former page of cards goes now (OR-1204-22): `?connector=` opened a card's
 * settings, `?name=&discovery=` marked what the catalogue had just installed, `?type=` preselected the
 * declaration form. Each has its own page since.
 */
export function legacyTarget(search: string): string | null {
  const params = new URLSearchParams(search);
  const connector = params.get("connector");
  if (connector) return `${installedConnectorHref(connector)}?settings=open`;
  const installed = params.get("name");
  if (installed)
    return `${installedConnectorHref(installed)}?discovery=${encodeURIComponent(params.get("discovery") ?? "")}`;
  const type = params.get("type");
  if (type) return `/connectors/installed/new?type=${encodeURIComponent(type)}`;
  return null;
}

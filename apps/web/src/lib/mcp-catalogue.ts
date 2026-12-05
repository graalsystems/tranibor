// SPDX-License-Identifier: Apache-2.0
/** The MCP catalogue as the console reads it (ADR 0065): filters and the words that explain an entry. */
import { matchesText, toggled, type CatalogueFilters } from "@/lib/catalogue";
import { tl } from "@/lib/i18n";
import type { McpCatalogueEntry } from "@/lib/types";

export function filterMcpEntries(entries: McpCatalogueEntry[], filters: CatalogueFilters): McpCatalogueEntry[] {
  return entries.filter(
    (e) =>
      matchesText([e.id, e.title, e.publisher, e.description].join(" "), filters.q) &&
      (!filters.category || e.categories.includes(filters.category)) &&
      (!toggled(filters, "official") || e.official) &&
      (!toggled(filters, "installable") || e.install === "installable"),
  );
}

/** How this organisation can install the entry: what the API says, else direct when the entry allows it (ADR 0105). */
export function routesOf(entry: McpCatalogueEntry): Array<"direct" | "gateway"> {
  return (
    entry.install_routes ??
    (entry.install === "installable" || entry.install === "needs_oauth" ? ["direct"] : [])
  );
}

/** Each person signs in to the server with their own account: no credential of the organisation's (ADR 0261). */
export function signsInPerPerson(entry: McpCatalogueEntry): boolean {
  return entry.auth === "oauth";
}

/** Why an entry cannot be installed from here; `null` when it can. */
export function whyNotInstallable(entry: McpCatalogueEntry): string | null {
  if (routesOf(entry).length > 0) return null;
  if (entry.install === "needs_oauth") {
    return tl("lib.mcpCatalogue.needsOAuth");
  }
  if (entry.install === "needs_hosting") {
    return tl("lib.mcpCatalogue.needsHosting");
  }
  return null;
}

/** How the entry authenticates, in words. */
export function authLabel(auth: string): string {
  if (auth === "none") return tl("lib.mcpCatalogue.auth.none");
  if (auth === "bearer") return tl("lib.mcpCatalogue.auth.bearer");
  if (auth === "oauth") return "OAuth";
  if (auth.startsWith("header:")) return tl("lib.mcpCatalogue.auth.header", { header: auth.slice("header:".length) });
  return auth;
}

/** The host of an entry's remote, the one the API must be able to reach. */
export function hostOf(entry: McpCatalogueEntry): string | null {
  return entry.egress_hosts?.[0] ?? null;
}

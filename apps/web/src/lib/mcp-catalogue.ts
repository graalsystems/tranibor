// SPDX-License-Identifier: Apache-2.0
/** The MCP catalogue as the console reads it (ADR 0065): filters and the words that explain an entry. */
import { matchesText, toggled, type CatalogueFilters } from "@/lib/catalogue";
import { tl } from "@/lib/i18n";
import type { McpCatalogueEntry, McpCatalogueSetting } from "@/lib/types";

/** The toggle that brings the local-process servers back: they run where an operator hosts them (ADR 0065). */
export const OPERATOR_TOGGLE = "operator";

/**
 * The servers a person is offered without asking: the hosted ones (`transport: remote`). A local process (stdio)
 * needs an operator to host it, so it is listed only behind the `operator` toggle.
 */
export function inScope(entries: McpCatalogueEntry[], filters: CatalogueFilters): McpCatalogueEntry[] {
  return toggled(filters, OPERATOR_TOGGLE) ? entries : entries.filter((e) => e.transport === "remote");
}

/**
 * A short, fixed list of servers the project has reviewed, in the order it shows them. An id the library does not
 * hold (or holds as a local process, hidden by default) is skipped, so the list never promises what is absent.
 */
export const FEATURED_IDS = ["notion", "linear", "github", "atlassian", "sentry", "figma"] as const;

export function featuredOf(entries: McpCatalogueEntry[]): McpCatalogueEntry[] {
  return FEATURED_IDS.flatMap((id) => entries.filter((e) => e.id === id && e.transport === "remote"));
}

/** The featured row is for a library nobody has searched yet: any search, category or toggle but the operator's hides it. */
export function showsFeatured(filters: CatalogueFilters): boolean {
  return !filters.q.trim() && !filters.category && filters.on.every((key) => key === OPERATOR_TOGGLE);
}

export function filterMcpEntries(entries: McpCatalogueEntry[], filters: CatalogueFilters): McpCatalogueEntry[] {
  return inScope(entries, filters).filter(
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

/**
 * Why the caller cannot install the entry here, as a sentence; `null` when they can. The server decides what the
 * caller may do and says why not (ADR 0074); the entry's own limits (OAuth, local process) come second.
 */
export function whyNot(entry: McpCatalogueEntry): string | null {
  return entry.can.install ? whyNotInstallable(entry) : (entry.cannot_reason ?? whyNotInstallable(entry));
}

/** How the entry authenticates, in words. */
export function authLabel(auth: string): string {
  if (auth === "none") return tl("lib.mcpCatalogue.auth.none");
  if (auth === "bearer") return tl("lib.mcpCatalogue.auth.bearer");
  if (auth === "oauth") return "OAuth";
  if (auth.startsWith("header:")) return tl("lib.mcpCatalogue.auth.header", { header: auth.slice("header:".length) });
  return auth;
}

/** The authentication a card says in two or three words: "Sign-in per person", "No key", "API key". */
export function authBrief(entry: McpCatalogueEntry): string {
  if (signsInPerPerson(entry)) return tl("lib.mcpCatalogue.brief.perPerson");
  if (entry.auth === "none") return tl("lib.mcpCatalogue.brief.none");
  return tl("lib.mcpCatalogue.brief.key");
}

/** The host of an entry's remote, the one the API must be able to reach. */
export function hostOf(entry: McpCatalogueEntry): string | null {
  return entry.egress_hosts?.[0] ?? null;
}

/** The settings an install of the entry asks for (finding #953): they form the server's address. */
export function settingsOf(entry: McpCatalogueEntry): McpCatalogueSetting[] {
  return entry.required_settings ?? [];
}

/** The values to send: each asked setting, trimmed; `null` while one is still empty. */
export function settingsBody(
  entry: McpCatalogueEntry,
  values: Record<string, string>,
): Record<string, string> | null {
  const body: Record<string, string> = {};
  for (const setting of settingsOf(entry)) {
    const value = (values[setting.name] ?? "").trim();
    if (!value) return null;
    body[setting.name] = value;
  }
  return body;
}

/**
 * The address the server will be called at: the entry's own, or its template with what was typed so far (a
 * placeholder still empty stays as it is). The API forms and checks the real one.
 */
export function formedUrl(
  entry: McpCatalogueEntry,
  values: Record<string, string>,
): string {
  if (entry.remote) return entry.remote.url;
  let url = entry.remote_template?.url ?? "";
  for (const setting of settingsOf(entry)) {
    const raw = (values[setting.name] ?? "").trim();
    const value = setting.kind === "url" ? raw.replace(/\/+$/, "") : raw;
    if (value) url = url.replace(`{${setting.name}}`, value);
  }
  return url;
}

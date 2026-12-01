// SPDX-License-Identifier: Apache-2.0
/** The connector catalogue as the console reads it (ADR 0074): the filters of the page. */
import { matchesProject, matchesText, toggled, type CatalogueFilters } from "@/lib/catalogue";
import type { ConnectorCatalogueEntry } from "@/lib/types";

/** The entries a filter lets through. Both scope toggles on, or none on, mean every scope. */
export function filterConnectorEntries(entries: ConnectorCatalogueEntry[], filters: CatalogueFilters): ConnectorCatalogueEntry[] {
  const org = toggled(filters, "organisation");
  const project = toggled(filters, "project");
  return entries.filter(
    (entry) =>
      (!filters.category || entry.family === filters.category) &&
      (org === project || (org ? entry.scope === "organisation" : entry.scope === "project")) &&
      matchesText([entry.display, entry.kind, entry.type, entry.family, ...entry.capabilities].join(" "), filters.q),
  );
}

/** One project as a project connector's panel lists it. */
export type ProjectRow = { slug: string; canConfigure: boolean };

/**
 * The projects of a project connector type, split the way its panel shows them: where it is
 * configured, then where the caller may configure it and has not yet. Both lists are sorted, and a
 * filter keeps the slugs that contain it. Every slug comes from the server (`configured_in`,
 * `can.configure_projects`): the console lists no project the caller cannot see.
 */
export function projectRows(entry: ConnectorCatalogueEntry, filter = ""): { configured: ProjectRow[]; notConfigured: ProjectRow[] } {
  const keep = (slug: string) => matchesProject(slug, filter);
  const may = new Set(entry.can.configure_projects);
  const configured = new Set(entry.configured_in);
  return {
    configured: [...configured]
      .filter(keep)
      .sort()
      .map((slug) => ({ slug, canConfigure: may.has(slug) })),
    notConfigured: [...may]
      .filter((slug) => !configured.has(slug) && keep(slug))
      .sort()
      .map((slug) => ({ slug, canConfigure: true })),
  };
}

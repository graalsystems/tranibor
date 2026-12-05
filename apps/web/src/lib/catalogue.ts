// SPDX-License-Identifier: Apache-2.0
/**
 * What the MCP and skills catalogues share on the client side (ADR 0065): a free-text match, the
 * filters of the page, and the way a count of stars is written. Pure functions, no React.
 */

import { intlLocale } from "./format";
import { tl, type MessageKey } from "./i18n";

export interface CatalogueFilters {
  /** Free text over what an entry says about itself. */
  q: string;
  /** A category of the catalogue; empty means every one. */
  category: string;
  /** The toggles that are on, by key (`official`, `installable`…). */
  on: string[];
}

export const NO_FILTERS: CatalogueFilters = { q: "", category: "", on: [] };

/** Every word of the search must appear somewhere in the entry's text, in any order. */
export function matchesText(haystack: string, q: string): boolean {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const text = haystack.toLowerCase();
  return words.every((word) => text.includes(word));
}

export function toggled(filters: CatalogueFilters, key: string): boolean {
  return filters.on.includes(key);
}

export function withToggle(filters: CatalogueFilters, key: string, on: boolean): CatalogueFilters {
  const rest = filters.on.filter((k) => k !== key);
  return { ...filters, on: on ? [...rest, key] : rest };
}

/** `63 088`, the way the console writes a count, in every locale: the group separator is a narrow no-break space. */
export function stars(count: number): string {
  return new Intl.NumberFormat(intlLocale()).format(count).replace(/[,\u00a0\u202f]/g, "\u202f");
}

/** The categories present in a list, sorted, each once. */
export function categoriesOf(entries: { categories: string[] }[]): string[] {
  return [...new Set(entries.flatMap((e) => e.categories))].sort();
}

/**
 * The catalogues' categories whose words differ from their code; any other (`cloud`, `design`, `finance`…, the
 * same word in English and French) is said from its code.
 */
const CATEGORY_KEYS: Record<string, MessageKey> = {
  "ai-ml": "lib.catalogue.category.ai-ml",
  browser: "lib.catalogue.category.browser",
  crm: "lib.catalogue.category.crm",
  data: "lib.catalogue.category.data",
  databases: "lib.catalogue.category.databases",
  "developer-tools": "lib.catalogue.category.developer-tools",
  engineering: "lib.catalogue.category.engineering",
  hr: "lib.catalogue.category.hr",
  knowledge: "lib.catalogue.category.knowledge",
  legal: "lib.catalogue.category.legal",
  observability: "lib.catalogue.category.observability",
  operations: "lib.catalogue.category.operations",
  product: "lib.catalogue.category.product",
  productivity: "lib.catalogue.category.productivity",
  "project-management": "lib.catalogue.category.project-management",
  research: "lib.catalogue.category.research",
  review: "lib.catalogue.category.review",
  sales: "lib.catalogue.category.sales",
  search: "lib.catalogue.category.search",
  security: "lib.catalogue.category.security",
  "source-control": "lib.catalogue.category.source-control",
  testing: "lib.catalogue.category.testing",
};

/** `developer-tools` → `Developer tools`, in the rendered locale; a category without words is said from its code. */
export function categoryLabel(category: string): string {
  const key = Object.hasOwn(CATEGORY_KEYS, category) ? CATEGORY_KEYS[category] : undefined;
  if (key) return tl(key);
  const spaced = category.replaceAll("-", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/** Whether a project's slug holds the filter of a panel that lists projects, whatever its case. */
export function matchesProject(slug: string, filter: string): boolean {
  const needle = filter.trim().toLowerCase();
  return !needle || slug.toLowerCase().includes(needle);
}

/**
 * The label of the button that opens an installed connector's projects: "Projects…" when the entry
 * has one installation, its name too when it has several, so two buttons never read the same.
 */
export function projectsLabel(connector: string, installations: number): string {
  return installations > 1 ? tl("lib.catalogue.projectsOf", { connector }) : tl("lib.catalogue.projects");
}

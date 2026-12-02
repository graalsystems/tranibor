// SPDX-License-Identifier: Apache-2.0
/** The skills catalogue as the console reads it (ADR 0065): filters, and the words that explain an entry. */
import { matchesText, toggled, type CatalogueFilters } from "@/lib/catalogue";
import { tl } from "@/lib/i18n";
import type { SkillCatalogueEntry } from "@/lib/types";

export function filterSkillEntries(entries: SkillCatalogueEntry[], filters: CatalogueFilters): SkillCatalogueEntry[] {
  return entries.filter(
    (e) =>
      matchesText([e.id, e.title, e.publisher, e.description].join(" "), filters.q) &&
      (!filters.category || e.categories.includes(filters.category)) &&
      (!toggled(filters, "bundled") || e.delivery === "bundled") &&
      (!toggled(filters, "permissive") || e.licence_class === "permissive") &&
      (!toggled(filters, "lowrisk") || e.risk !== "high"),
  );
}

/** Whether the install button can be pressed, and the label it carries. */
export function installAction(entry: SkillCatalogueEntry): { label: string; disabled: boolean } {
  switch (entry.state) {
    case "installed":
      return { label: tl("lib.skillCatalogue.installed"), disabled: true };
    case "pending_review":
      return { label: tl("lib.skillCatalogue.pendingReview"), disabled: true };
    case "blocked":
      return { label: tl("lib.skillCatalogue.install"), disabled: true };
    case "update":
      return { label: tl("lib.skillCatalogue.update"), disabled: false };
    default:
      return { label: tl("lib.skillCatalogue.install"), disabled: false };
  }
}

/** What the person is told before confirming: what they take on, in the order that matters. */
export function confirmationLines(entry: SkillCatalogueEntry): string[] {
  const lines = [
    tl(entry.files === 1 ? "lib.skillCatalogue.files.one" : "lib.skillCatalogue.files.many", {
      n: entry.files,
      size: (entry.bytes / 1024).toFixed(1),
      repo: entry.repo.replace("https://github.com/", ""),
      sha: entry.sha.slice(0, 12),
    }),
    // "Licence" is the same word in English and French.
    `Licence ${entry.licence} (${entry.licence_class}).`,
    entry.findings_count === 0
      ? tl("lib.skillCatalogue.scanClean")
      : tl(entry.findings_count === 1 ? "lib.skillCatalogue.scanFound.one" : "lib.skillCatalogue.scanFound.many", {
          n: entry.findings_count,
        }),
  ];
  if (entry.licence_class === "copyleft") {
    lines.push(tl("lib.skillCatalogue.copyleft"));
  }
  if (entry.risk === "high") {
    lines.push(tl("lib.skillCatalogue.highRisk"));
  }
  if (entry.delivery === "git") lines.push(tl("lib.skillCatalogue.fetchedFromGit"));
  return lines;
}

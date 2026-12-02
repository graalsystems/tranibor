// SPDX-License-Identifier: Apache-2.0
import { translate, type MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import type {
  ConnectorDto,
  WorkflowCatalogueAgent,
  WorkflowCatalogueEntry,
} from "@/lib/types";

/** What the deployment provides when a project configures nothing (readiness: `PROVIDED_BY_THE_DEPLOYMENT`). */
export const PROVIDED = new Set(["runtime", "gateway", "memory", "tracker"]);

export type RepositoryFilter = "any" | "without" | "with";

const english: Translate = (key, values) => translate("en", key, values);

/** Where a catalogue entry comes from, as a reader says it; `t` is the page's translator (ADR 0241). */
export function sourceLabel(source: string, t: Translate = english): string {
  if (source === "core") return t("workflow.catalogue.sourceCore");
  if (source === "org") return t("workflow.catalogue.sourceOrg");
  if (source.startsWith("template:"))
    return t("workflow.catalogue.sourceTemplate", {
      name: source.slice("template:".length),
    });
  if (source.startsWith("plugin:"))
    return t("workflow.catalogue.sourcePlugin", {
      name: source.slice("plugin:".length),
    });
  return source;
}

export type PreviewLine = {
  capability: string;
  state: "configured" | "provided" | "missing";
  reason: string;
};

/**
 * The project's readiness as it would be for this entry (ADR 0111 §3), from what the console knows: a
 * connector of that kind, else what the deployment provides, else missing. A preview, not the verdict:
 * the readiness panel says the rest once the workflow is adopted.
 */
export function readinessPreview(
  entry: WorkflowCatalogueEntry,
  connectors: ConnectorDto[],
): PreviewLine[] {
  const kinds = new Set(connectors.map((c) => c.kind));
  return entry.requires.map((r) => ({
    capability: r.capability,
    state: kinds.has(r.capability)
      ? "configured"
      : PROVIDED.has(r.capability)
        ? "provided"
        : "missing",
    reason: r.reasons[0] ?? "",
  }));
}

export function unresolved(
  entry: WorkflowCatalogueEntry,
): WorkflowCatalogueAgent[] {
  return entry.agents.filter((a) => a.resolution === "unresolved");
}

/** The message key of how an agent of an entry is resolved (ADR 0241). */
export const RESOLUTION_KEY: Record<
  WorkflowCatalogueAgent["resolution"],
  MessageKey
> = {
  org: "workflow.catalogue.resolutionOrg",
  plugin: "workflow.catalogue.resolutionPlugin",
  remote: "workflow.catalogue.resolutionRemote",
  catalogue: "workflow.catalogue.resolutionCatalogue",
  unresolved: "workflow.catalogue.resolutionUnresolved",
};

/** How an agent of an entry is resolved, in English; a translated page reads `RESOLUTION_KEY` with its `t`. */
export const RESOLUTION_TEXT = Object.fromEntries(
  Object.entries(RESOLUTION_KEY).map(([resolution, key]) => [
    resolution,
    english(key),
  ]),
) as Record<WorkflowCatalogueAgent["resolution"], string>;

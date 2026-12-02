// SPDX-License-Identifier: Apache-2.0
import { usd } from "@/lib/format";
import { isDefaultNetwork, networkSummary } from "@/lib/network";
import { effectiveBindings, isLegacyDefault, summaryOf } from "@/lib/memories";
import type { AgentSpec } from "@/lib/types";
import { declaresWorkspace, effectiveWorkspace } from "@/lib/workspace";
import { english, type Translate } from "./registry";

/**
 * What a spec says in one line per section (S39-05), kept apart from the builder so the read view of a
 * version (S40-12) can say the same words without loading the whole form.
 */

export type SectionId =
  | "model"
  | "limits"
  | "skills"
  | "tools"
  | "network"
  | "knowledge"
  | "memory"
  | "evals"
  | "workspace";

/** Where an agent leaves a component to its project, in the words the console uses everywhere (ADR 0127). */
export const INHERITED = "Inherited from the project";

export type ToolSourceId = "catalogue" | "extensions" | "web";

/**
 * The three tool sources a version may close (ADR 0127). `null` means the field is ABSENT: the source is
 * left to the project. A list, even an empty one, closes it: the run gets what the version names.
 */
export function toolSources(
  spec: Pick<AgentSpec, "tools">,
  t: Translate = english,
): Array<{ id: ToolSourceId; label: string; named: string[] | null }> {
  return [
    {
      id: "catalogue",
      label: t("agents.toolSource.catalogue"),
      named: spec.tools?.catalogue ?? null,
    },
    {
      id: "extensions",
      label: t("agents.toolSource.extensions"),
      named: spec.tools?.extensions ?? null,
    },
    {
      id: "web",
      label: t("agents.toolSource.web"),
      named: spec.tools?.web ?? null,
    },
  ];
}

/**
 * What a version leaves to its project, as ADR 0127 §7 says it (mirrors `tranibor_core.agent_completeness`):
 * a remote (a2a) agent is complete by construction, a voice agent needs only its model. The Access tab
 * says the same from the API for one project; this one reads the spec alone, so a page may say it without one.
 */
export function missingComponents(spec: AgentSpec): string[] {
  const kind = spec.runtime?.kind as string | undefined;
  if (kind === "a2a") return [];
  const missing: string[] = [];
  if (!spec.model?.trim()) missing.push("model");
  if (kind === "voice") return missing;
  for (const source of toolSources(spec))
    if (source.named === null) missing.push(`tools.${source.id}`);
  if (inheritsMemory(spec)) missing.push("memories");
  return missing;
}

function toolsSummary(spec: AgentSpec, servers: number, t: Translate): string {
  const named = toolSources(spec, t)
    .filter((source) => source.named !== null)
    .map(
      (source) =>
        `${source.id} ${source.named!.length === 0 ? t("agents.summary.none") : source.named!.length}`,
    );
  const parts = [
    servers
      ? servers === 1
        ? t("agents.summary.serversOne")
        : t("agents.summary.serversMany", { count: servers })
      : null,
    ...named,
  ].filter((part): part is string => part !== null);
  return parts.length ? parts.join(" · ") : t("agents.inheritedLower");
}

/** A version that says neither `memories` nor the legacy `memory` leaves the memories to its project. */
export const inheritsMemory = (
  spec: Pick<AgentSpec, "memories" | "memory">,
): boolean => spec.memories == null && spec.memory == null;

/** One line per folded section: what it holds now, so a closed section still tells. */
export function sectionSummaries(
  spec: AgentSpec,
  t: Translate = english,
): Record<SectionId, string> {
  const turns = spec.limits?.max_turns;
  const limits = [
    turns != null
      ? turns === 1
        ? t("agents.summary.turnsOne")
        : t("agents.summary.turnsMany", { count: turns })
      : null,
    spec.limits?.max_minutes != null ? `${spec.limits.max_minutes} min` : null,
    spec.budget?.run_usd != null
      ? t("agents.summary.aRun", { usd: usd(spec.budget.run_usd) })
      : null,
    spec.budget?.daily_usd != null
      ? t("agents.summary.aDay", { usd: usd(spec.budget.daily_usd) })
      : null,
    spec.budget?.monthly_usd != null
      ? t("agents.summary.aMonth", { usd: usd(spec.budget.monthly_usd) })
      : null,
  ].filter((part): part is string => part !== null);
  const skills = (spec.skills ?? []).length;
  const servers = (spec.mcp_servers ?? []).filter((s) => s.connector).length;
  const bases = (spec.knowledge ?? []).length;
  const cases = (spec.evals ?? []).length;
  return {
    model: `${spec.model || t("agents.inheritedLower")} · ${spec.backend || t("agents.summary.projectBackend")}`,
    limits: limits.length
      ? limits.join(" · ")
      : t("agents.summary.roleDefaults"),
    skills: skills
      ? t("agents.summary.attached", { count: skills })
      : t("agents.summary.none"),
    tools: toolsSummary(spec, servers, t),
    network: networkSummary(spec.network),
    knowledge: bases
      ? bases === 1
        ? t("agents.summary.basesOne")
        : t("agents.summary.basesMany", { count: bases })
      : t("agents.summary.none"),
    memory: inheritsMemory(spec)
      ? t("agents.inheritedLower")
      : summaryOf(effectiveBindings(spec)),
    evals:
      cases === 1
        ? t("agents.summary.casesOne")
        : t("agents.summary.casesMany", { count: cases }),
    workspace: declaresWorkspace(spec)
      ? effectiveWorkspace(spec)
      : t("agents.summary.defaultWorkspace", {
          mode: effectiveWorkspace(spec),
        }),
  };
}

/** A section starts open when it holds something other than the default. */
export function openByDefault(spec: AgentSpec): Record<SectionId, boolean> {
  const spent = [
    spec.budget?.run_usd,
    spec.budget?.daily_usd,
    spec.budget?.monthly_usd,
    spec.limits?.max_turns,
    spec.limits?.max_minutes,
  ];
  return {
    model: Boolean(spec.model || spec.backend),
    limits: spent.some((v) => v != null),
    skills: (spec.skills ?? []).length > 0,
    tools:
      (spec.mcp_servers ?? []).length > 0 ||
      toolSources(spec).some((source) => source.named !== null),
    network: !isDefaultNetwork(spec.network),
    knowledge: (spec.knowledge ?? []).length > 0,
    memory: !isLegacyDefault(effectiveBindings(spec)),
    evals: (spec.evals ?? []).length > 0,
    workspace: spec.workspace != null,
  };
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { GroupPicker } from "@/components/pickers/directory";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { EffortSelect } from "@/components/effort-select";
import { Button, Card, Input, Select } from "@/components/ui";
import { useDraft } from "@/components/workflows/draft";
import {
  DecisionActorFields,
  DecisionProblems,
  decisionProblems,
  decisionSpec,
  draftOf,
  EditDecisionActor,
} from "@/components/workflows/decision-actor-form";
import { describeActor } from "@/components/workflows/document";
import { operations } from "@/components/workflows/operations";
import { api } from "@/lib/api";
import { effortOf } from "@/lib/effort";
import type {
  Agent,
  AgentCatalogueEntry,
  Effort,
  WorkflowOperation,
} from "@/lib/types";
import { useMessages } from "@/lib/i18n";

const NAME = /^[a-z][a-z0-9_-]{0,62}$/;
const ROLE = /^[a-z][a-z0-9_]{1,31}$/;

/** An agent a workflow may name here (ADR 0111 §2): the organisation's, or the platform catalogue's. */
export type OfferedAgent = {
  slug: string;
  display: string;
  role: string;
  installed: boolean;
};

/**
 * The agents a picker offers: the organisation's own and common agents (never a personal or another
 * project's, ADR 0061; never a retired one), then the platform catalogue's internal entries not installed
 * yet, which install themselves when the workflow is published (ADR 0040 §5).
 */
export function offeredAgents(
  agents: Agent[],
  catalogue: AgentCatalogueEntry[],
): OfferedAgent[] {
  const roles = new Map(catalogue.map((e) => [e.slug, e.role]));
  const ownAgents = agents
    .filter(
      (a) =>
        (a.scope ?? "org") !== "personal" &&
        a.scope !== "project" &&
        a.lifecycle !== "retired",
    )
    .filter((a) => a.kind !== "external")
    .map((a) => ({
      slug: a.slug,
      display: a.display_name,
      role: roles.get(a.slug) ?? "work",
      installed: true,
    }));
  const seen = new Set(ownAgents.map((a) => a.slug));
  const fromCatalogue = catalogue
    .filter((e) => e.kind === "internal" && !e.installed && !seen.has(e.slug))
    .map((e) => ({
      slug: e.slug,
      display: e.display_name,
      role: e.role,
      installed: false,
    }));
  return [...ownAgents, ...fromCatalogue];
}

/** The workflow's actors (ADR 0112 §2): who acts in it, added, edited (a decision, ADR 0121) and removed as typed operations. */
export function ActorsPanel({ org }: { org: string }) {
  const { t } = useMessages();
  const draft = useDraft();
  const actors = Object.entries(draft.document?.actors ?? {});
  const [editing, setEditing] = useState<string | null>(null);
  return (
    <Card title={t("workflow.actors.title")}>
      <div className="space-y-3 text-sm" data-testid="actors-panel">
        <ul className="space-y-2" aria-label={t("workflow.actors.list")}>
          {actors.map(([name, actor]) => (
            <li key={name} className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="min-w-0">
                  <code>{name}</code> — {describeActor(actor, t)}
                </span>
                <span className="flex gap-2">
                  {(actor.type === "decision" || actor.type === "agent") && (
                    <button
                      type="button"
                      className="text-xs text-ink-muted underline hover:text-ink"
                      aria-label={t("workflow.actors.editLabel", { name })}
                      aria-expanded={editing === name}
                      onClick={() => setEditing(editing === name ? null : name)}
                    >
                      {t("workflow.actors.edit")}
                    </button>
                  )}
                  <button
                    type="button"
                    className="text-xs text-ink-muted underline hover:text-danger-text"
                    aria-label={t("workflow.actors.removeLabel", { name })}
                    onClick={() =>
                      void draft.apply(operations.removeActor(name))
                    }
                  >
                    {t("workflow.actors.remove")}
                  </button>
                </span>
              </div>
              {editing === name && actor.type === "agent" && (
                <EditAgentActor
                  name={name}
                  effort={effortOf((actor as { effort?: unknown }).effort)}
                  apply={draft.apply}
                  busy={draft.busy}
                  onDone={() => setEditing(null)}
                />
              )}
              {editing === name && actor.type === "decision" && (
                <EditDecisionActor
                  name={name}
                  actor={actor}
                  apply={draft.apply}
                  busy={draft.busy}
                  onDone={() => setEditing(null)}
                />
              )}
            </li>
          ))}
        </ul>
        <AddActorForm org={org} taken={new Set(actors.map(([name]) => name))} />
      </div>
    </Card>
  );
}

/** An agent step's reasoning effort (ADR 0255): its own wins over the agent version's; empty follows the version. */
function EditAgentActor({
  name,
  effort,
  apply,
  busy,
  onDone,
}: {
  name: string;
  effort: Effort | null;
  apply: (...ops: WorkflowOperation[]) => Promise<boolean>;
  busy: boolean;
  onDone: () => void;
}) {
  const [chosen, setChosen] = useState<Effort | null>(effort);
  return (
    <form
      className="space-y-2 border-l-2 border-line pl-3"
      aria-label={`Edit the agent ${name}`}
      onSubmit={(event) => {
        event.preventDefault();
        void apply(operations.actorField(name, "effort", chosen)).then((ok) => {
          if (ok) onDone();
        });
      }}
    >
      <div className="space-y-1">
        <span className="text-xs text-ink-muted">
          Reasoning effort of this step
        </span>
        <EffortSelect
          value={chosen}
          onChange={setChosen}
          inherit="The agent version's"
        />
      </div>
      <div className="flex items-center gap-2">
        <Button size="sm" type="submit" disabled={chosen === effort || busy}>
          Save
        </Button>
        <Button size="sm" type="button" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function AddActorForm({ org, taken }: { org: string; taken: Set<string> }) {
  const { t } = useMessages();
  const draft = useDraft();
  const agents = useQuery({
    queryKey: ["agents", org],
    queryFn: () => api.agents(org),
    enabled: !!org,
  });
  const catalogue = useQuery({
    queryKey: ["agent-catalogue", org],
    queryFn: () => api.agentCatalogue(org),
    enabled: !!org,
  });
  const offered = offeredAgents(agents.data ?? [], catalogue.data ?? []);
  const [kind, setKind] = useState<
    "agent" | "human" | "job" | "decision" | "system"
  >("agent");
  const [name, setName] = useState("");
  const [agent, setAgent] = useState("");
  const [role, setRole] = useState("");
  const [group, setGroup] = useState("");
  const [sla, setSla] = useState("24");
  const [command, setCommand] = useState("");
  const [decision, setDecision] = useState(() => draftOf());
  const [effort, setEffort] = useState<Effort | null>(null);
  const problems = kind === "decision" ? decisionProblems(decision, t) : [];
  const chosen = offered.find((a) => a.slug === agent);
  const effectiveRole = role || chosen?.role || "";
  const effectiveName =
    name ||
    (kind === "agent"
      ? agent.replace(/-/g, "_")
      : kind === "human"
        ? group.replace(/-/g, "_")
        : kind === "decision"
          ? decision.role
          : "");
  const valid =
    NAME.test(effectiveName) &&
    !taken.has(effectiveName) &&
    (kind === "agent"
      ? !!agent && ROLE.test(effectiveRole)
      : kind === "human"
        ? !!group
        : kind === "job"
          ? ROLE.test(role) && command.trim() !== ""
          : kind === "decision"
            ? problems.length === 0
            : true);

  function spec(): Record<string, unknown> {
    if (kind === "agent")
      return {
        type: "agent",
        role: effectiveRole,
        agent,
        ...(effort ? { effort } : {}),
      };
    if (kind === "human")
      return sla
        ? { type: "human", group: group, sla_hours: Number(sla) }
        : { type: "human", group: group };
    if (kind === "job")
      return { type: "job", role, command: command.trim().split(/\s+/) };
    if (kind === "decision") return decisionSpec(decision);
    return { type: "system" };
  }

  return (
    <form
      className="space-y-2 border-t border-line pt-3"
      aria-label={t("workflow.actors.addForm")}
      onSubmit={(event) => {
        event.preventDefault();
        void draft
          .apply(operations.addActor(effectiveName, spec()))
          .then((ok) => {
            if (!ok) return;
            setName("");
            setAgent("");
            setRole("");
            setEffort(null);
            setDecision(draftOf());
          });
      }}
    >
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("workflow.actors.add")}
        </span>
        <Select
          value={kind}
          onChange={(e) => setKind(e.target.value as typeof kind)}
        >
          <option value="agent">{t("workflow.actors.kindAgent")}</option>
          <option value="human">{t("workflow.actors.kindHuman")}</option>
          <option value="job">{t("workflow.actors.kindJob")}</option>
          <option value="decision">{t("workflow.actors.kindDecision")}</option>
          <option value="system">{t("workflow.actors.kindSystem")}</option>
        </Select>
      </label>
      {kind === "agent" && (
        <>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("workflow.actors.agent")}
            </span>
            <Select value={agent} onChange={(e) => setAgent(e.target.value)}>
              <option value="">—</option>
              {offered.map((a) => (
                <option key={a.slug} value={a.slug}>
                  {a.display} ({a.slug}) —{" "}
                  {a.installed
                    ? t("workflow.actors.inOrg")
                    : t("workflow.actors.installedWhenPublished")}
                </option>
              ))}
            </Select>
          </label>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("workflow.actors.role")}
            </span>
            <Input
              value={effectiveRole}
              onChange={(e) => setRole(e.target.value)}
            />
          </label>
          <div className="space-y-1">
            <span className="text-xs text-ink-muted">
              Reasoning effort of this step
            </span>
            <EffortSelect
              value={effort}
              onChange={setEffort}
              inherit="The agent version's"
            />
          </div>
        </>
      )}
      {kind === "human" && (
        <div className="grid grid-cols-2 gap-2">
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("workflow.actors.group")}
            </span>
            <GroupPicker
              org={org}
              aria-label={t("workflow.actors.group")}
              value={group}
              onChange={setGroup}
            />
          </label>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("workflow.actors.slaHours")}
            </span>
            <Input
              type="number"
              min={1}
              value={sla}
              onChange={(e) => setSla(e.target.value)}
            />
          </label>
        </div>
      )}
      {kind === "job" && (
        <>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("workflow.actors.role")}
            </span>
            <Input value={role} onChange={(e) => setRole(e.target.value)} />
          </label>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("workflow.actors.command")}
            </span>
            <Input
              value={command}
              onChange={(e) => setCommand(e.target.value)}
            />
          </label>
        </>
      )}
      {kind === "decision" && (
        <>
          <DecisionActorFields draft={decision} onChange={setDecision} />
          <DecisionProblems problems={problems} />
        </>
      )}
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("workflow.actors.name")}
        </span>
        <Input
          value={effectiveName}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      {taken.has(effectiveName) && (
        <p className="text-xs text-warn">{t("workflow.actors.nameTaken")}</p>
      )}
      <Button size="sm" type="submit" disabled={!valid || draft.busy}>
        {t("workflow.actors.submit")}
      </Button>
    </form>
  );
}

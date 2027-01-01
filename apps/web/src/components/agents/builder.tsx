// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The agent builder (S32-01, plan item 0): every field of an agent's version is editable here —
 * instructions, model, backend, limits, budget, skills, MCP servers and their tool patterns, knowledge
 * bases and memory scope — with, on the side, what each choice costs and allows. The definition stays data (`AgentSpec`); this is
 * a form on top of it, not a canvas.
 *
 * S39-05: it takes a full page. The basics (name, slug, description, instructions) are always open;
 * every other section folds and says its current value in one line, and opens on its own when it
 * holds something other than the default (`openByDefault`). The trial and what the draft costs sit
 * in a sticky panel on the right from 1280 px, under the form below.
 *
 * Loaded lazily (`next/dynamic`) by the pages that open it: it is the heaviest form of the console
 * and most visits never open it.
 */
import { ProjectPicker } from "@/components/pickers/directory";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useId, useState, type ReactNode } from "react";
import {
  Button,
  Disclosure,
  ErrorNote,
  Input,
  Select,
  Textarea,
  tabClasses,
} from "@/components/ui";
import { diffSpecs } from "@/lib/agent-diff";
import { ApiError, api } from "@/lib/api";
import {
  type CeilingNetwork,
  flaggedByCeiling,
  isDefaultNetwork,
  networkMode,
  parseHosts,
} from "@/lib/network";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { english, scopeHint, scopeLabel, type Translate } from "./registry";
import { refusalSentence, MAX_MESSAGE } from "./history";
import { ChangeList } from "./spec-changes";
import { TagEditor } from "./tags";
import {
  openByDefault,
  sectionSummaries,
  type SectionId,
} from "./spec-summary";
import { MemoryBindingsEditor } from "./memory-bindings";
import {
  describe,
  effectiveBindings,
  writesTo,
  labelOf,
  type Binding,
} from "@/lib/memories";
import { EvalSuiteEditor, TrialBench } from "./trial";
import { usableModels } from "@/lib/usable-models";
import { EffortSelect } from "@/components/effort-select";
import { ModelMark } from "@/components/model-mark";
import { ModelRefusal, useModelVerdict } from "@/components/model-refusal";
import { someOf, usd } from "@/lib/format";
import {
  grantNames,
  keepBounds,
  noToolLabel,
  type ToolGrant,
} from "@/lib/mcp-tools";
import { workspaceLabel, type Workspace } from "@/lib/workspace";
import { LANGUAGES, languageLabel } from "@/lib/language";
import type {
  Agent,
  AgentNetwork,
  AgentSpec,
  CodeRuntime,
  UsableModel,
  KnowledgeBase,
  MemoryStore,
  OrgConnector,
  Skill,
} from "@/lib/types";

/** The model profiles a project maps to models (its settings, `models.yaml`). */
export const MODEL_PROFILES = [
  "standard",
  "strong",
  "cheap",
  "by_size",
] as const;

/** Statuses of a skill that cannot be carried: archived, or not yet approved (S32-06). */
const SKILL_UNUSABLE = new Set([
  "archived",
  "pending_review",
  "rejected",
  "quarantined",
]);

export { openByDefault, sectionSummaries, type SectionId };

/** Who a knowledge base is served to: an agent reading it runs only in those projects. */
export function servedTo(base: KnowledgeBase, t: Translate = english): string {
  if (base.scope === "org") return t("agents.builder.servedOrg");
  if (base.scope === "projects")
    return (base.projects ?? []).length
      ? t("agents.builder.servedProjects", {
          projects: someOf(base.projects ?? []),
        })
      : t("agents.builder.noProjectYet");
  return (base.groups ?? []).length
    ? t("agents.builder.servedGroups", { groups: someOf(base.groups ?? []) })
    : t("agents.builder.noGroupYet");
}

export function skillUsable(skill: Skill): boolean {
  return !SKILL_UNUSABLE.has(skill.status);
}

/** A tool pattern — a name, or a `prefix_*` — matches an operation's name. */
export function toolMatches(pattern: string, name: string): boolean {
  const p = pattern.trim();
  if (!p) return false;
  return p.endsWith("*") ? name.startsWith(p.slice(0, -1)) : name === p;
}

/** The operations of a connector an MCP server entry lets the agent call. */
export function reachedOperations(
  connector: OrgConnector | undefined,
  tools: string[],
) {
  return (connector?.operations ?? []).filter((op) =>
    tools.some((t) => toolMatches(t, op.name)),
  );
}

function parseTools(text: string): string[] {
  return text
    .split(/[\s,]+/)
    .map((t) => t.trim())
    .filter(Boolean);
}

function numberOrNull(text: string): number | null {
  if (text.trim() === "") return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
}

/** How a version runs: a coding agent of the runner (`acp`) or code in an operator-named image (ADR 0063). */
export type RuntimeKind = "acp" | "code";

/** The name of each runtime, a key of the catalogue (ADR 0241): translated where it is shown. */
export const RUNTIME_LABELS: Record<RuntimeKind, MessageKey> = {
  acp: "agents.builder.runtime.acp",
  code: "agents.builder.runtime.code",
};

export function runtimeKind(spec: AgentSpec): RuntimeKind {
  return spec.runtime?.kind === "code" ? "code" : "acp";
}

/** The spec as the API takes it: empty fields left out, so the project's defaults apply. */
export function cleanSpec(spec: AgentSpec): AgentSpec {
  const { runtime: drafted, effort, ...rest } = spec;
  // A code agent runs as the `code` backend: the API refuses a `backend` beside it.
  const code = drafted?.kind === "code";
  return {
    ...rest,
    ...(drafted?.kind === "code"
      ? {
          runtime: {
            kind: "code" as const,
            image: drafted.image.trim(),
            command: (drafted.command ?? [])
              .map((a) => a.trim())
              .filter(Boolean),
            api_format: drafted.api_format ?? "openai",
          },
        }
      : {}),
    instructions: spec.instructions ?? "",
    // `auto` is what an unset effort means: it stays out of the version, so no digest moves for it.
    ...(effort && effort !== "auto" ? { effort } : {}),
    model: spec.model || null,
    backend: code ? null : spec.backend || null,
    limits: {
      max_turns: spec.limits?.max_turns ?? null,
      max_minutes: spec.limits?.max_minutes ?? null,
    },
    budget: {
      ...spec.budget,
      run_usd: spec.budget?.run_usd ?? null,
      daily_usd: spec.budget?.daily_usd ?? null,
      monthly_usd: spec.budget?.monthly_usd ?? null,
    },
    skills: spec.skills ?? [],
    mcp_servers: (spec.mcp_servers ?? []).filter((s) => s.connector),
    knowledge: spec.knowledge ?? [],
    // The console writes `memories` only (S40-11): the legacy `memory` is read when a version has no list,
    // then left at its default — the API refuses both.
    memories: effectiveBindings(spec),
    memory: "project",
    evals: (spec.evals ?? []).filter((c) => c.name.trim()),
    // Nothing written is the default: the API keeps the version's digest as it was.
    network: isDefaultNetwork(spec.network) ? undefined : spec.network,
    // Left unsaid, a run writes as before and the digest does not move (S51-03, ADR 0119).
    workspace: spec.workspace ?? undefined,
    tools: cleanTools(spec.tools),
    // Left unsaid, the agent writes in English and the digest does not move.
    language: spec.language || undefined,
  };
}

/**
 * The tool sources as the API takes them (ADR 0127): a source the author left to the project is ABSENT,
 * never `null` or `[]` (an empty list closes it), so an unchanged version keeps its digest.
 */
export function cleanTools(
  tools: AgentSpec["tools"],
): AgentSpec["tools"] | undefined {
  if (!tools) return undefined;
  const out: NonNullable<AgentSpec["tools"]> = {};
  if (tools.scripts != null) out.scripts = tools.scripts;
  if (tools.catalogue != null) out.catalogue = tools.catalogue;
  if (tools.extensions != null) out.extensions = tools.extensions;
  if (tools.web != null) out.web = tools.web;
  return Object.keys(out).length ? out : undefined;
}

/** Slugs a page of the console already uses: `/agents/new` is a static route (S39-05). */
export const RESERVED_SLUGS = ["new"] as const;

/**
 * The slug an agent's name suggests: lowercase, accents stripped, anything else a dash, 2 to 63
 * characters, starting with a letter. A reserved slug, or a name that leaves nothing, gives "".
 */
export function slugFromName(name: string): string {
  let slug = name
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/['\u2019]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  if (/^[0-9]/.test(slug)) slug = `a-${slug}`;
  slug = slug.slice(0, 63).replace(/-+$/, "");
  if (slug.length < 2 || (RESERVED_SLUGS as readonly string[]).includes(slug))
    return "";
  return slug;
}

/** Why a slug cannot be used, or null. */
export function slugProblem(
  slug: string,
  t: Translate = english,
): string | null {
  if (!slug) return null;
  if ((RESERVED_SLUGS as readonly string[]).includes(slug))
    return t("agents.builder.slugReserved", { slug });
  if (!/^[a-z][a-z0-9-]{1,62}$/.test(slug))
    return t("agents.builder.slugPattern");
  return null;
}

type Mode = { kind: "create" } | { kind: "version"; agent: Agent };

/** Where a saved revision went, from the answer's `channels` (S40-02): the sentence is the server's fact, not a guess. */
export function publishedSentence(
  published: { version: number; channels?: Array<"stable" | "candidate"> },
  agent: Pick<Agent, "stable_version">,
  t: Translate = english,
): string {
  const channels = published.channels ?? [];
  const version = published.version;
  if (channels.includes("stable"))
    return t("agents.builder.publishedProduction", { version });
  if (channels.includes("candidate"))
    return t("agents.builder.publishedTesting", { version });
  return agent.stable_version != null
    ? t("agents.builder.publishedStill", {
        version,
        stable: agent.stable_version,
      })
    : t("agents.builder.publishedSaved", { version });
}

export function AgentBuilder({
  org,
  mode,
  start = {},
  initial,
  initialSample,
  scopes,
  onDone,
  onCreated,
  onBack,
  onCancel,
}: {
  org: string;
  mode: Mode;
  /** The version one starts from: the latest, for a new version. */
  start?: AgentSpec;
  /** What the first step of the page collected (create mode). */
  /** The input "Try it" starts with, such as a drafted agent's sample (S39-05). */
  initialSample?: { title?: string; body?: string };
  initial?: {
    display_name?: string;
    slug?: string;
    description?: string;
    scope?: string;
    project?: string;
  };
  /**
   * Create mode: who the agent may belong to, among what the person may create (ADR 0061) and the
   * projects to choose from. Absent, no scope is asked and the API's default (the organisation) applies.
   */
  scopes?: {
    options: Array<"org" | "project" | "personal">;
    projects: string[];
  };
  onDone?: (message: string) => void;
  /** Create mode: the agent that was registered, to go and read it. */
  onCreated?: (agent: Agent) => void;
  /** Create mode: the way back to the first step. */
  onBack?: () => void;
  /** Version mode: leave the editor without publishing (S40-12). */
  onCancel?: () => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [name, setName] = useState(initial?.display_name ?? "");
  const [slug, setSlug] = useState(
    initial?.slug ?? slugFromName(initial?.display_name ?? ""),
  );
  // The slug follows the name until a person edits it: it never changes once the agent exists.
  const [slugTouched, setSlugTouched] = useState(false);
  const [description, setDescription] = useState(initial?.description ?? "");
  const [tags, setTags] = useState<string[]>([]);
  const wanted =
    scopes?.options.find((s) => s === initial?.scope) ?? scopes?.options[0];
  const [scope, setScope] = useState<
    "org" | "project" | "personal" | undefined
  >(wanted);
  const [project, setProject] = useState(initial?.project ?? "");
  const projectChoice = project || scopes?.projects[0] || "";
  const [spec, setSpec] = useState<AgentSpec>(() => ({
    ...start,
    limits: { ...start.limits },
    budget: { ...start.budget },
    skills: [...(start.skills ?? [])],
    mcp_servers: (start.mcp_servers ?? []).map((s) => ({
      ...s,
      tools: [...(s.tools ?? [])],
    })),
    knowledge: (start.knowledge ?? []).map((k) => ({ ...k })),
    // The bindings the version has, or what its legacy `memory` means: the editor works on the list.
    memories: effectiveBindings(start),
    memory: "project",
    evals: (start.evals ?? []).map((c) => ({ ...c })),
  }));
  const [error, setError] = useState<string | null>(null);
  const [failing, setFailing] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [panel, setPanel] = useState<"try" | "costs" | "changes">("try");
  // Version mode (S40-12): the version the author started from is what `base_version` names, kept until
  // they publish on top of a newer one on purpose; the message is required.
  const [base, setBase] = useState(
    mode.kind === "version" ? mode.agent.latest_version : 0,
  );
  const [message, setMessage] = useState("");
  const [stale, setStale] = useState<{
    latest: number;
    author: string | null;
  } | null>(null);
  const [discarding, setDiscarding] = useState(false);
  // New organisation and project agents are released through testing unless the author says otherwise (S40-02, ADR 0071).
  const [viaTesting, setViaTesting] = useState(true);

  // Only the models the organisation lets an agent use (`/admin/models`, ADR 0060).
  // Asked for the project and the agent it edits, each model says whether the data policy admits it for what the
  // agent can reach (ADR 0351, S106-20); a new agent has no slug yet: the project alone is sent, the API then
  // answers for the project's floor.
  const dataContext = {
    project:
      mode.kind === "version"
        ? (mode.agent.project ?? undefined)
        : scope === "project"
          ? projectChoice || undefined
          : undefined,
    agent: mode.kind === "version" ? mode.agent.slug : undefined,
  };
  const models = useQuery({
    queryKey: ["usable-models", org, dataContext.project ?? null, dataContext.agent ?? null],
    queryFn: () => usableModels(org, { usage: "agent", ...dataContext }),
    retry: false,
  });
  // What the policy's mode makes of `allowed` (S106-26): `off` shows nothing, `report` a soft note on a model
  // that stays selectable, `enforce` a model that is listed but cannot be chosen.
  const verdict = useModelVerdict(org);
  const forbidden = (models.data ?? []).filter((m) => verdict(m) === "refuse");
  const wouldRefuse = (models.data ?? []).filter((m) => verdict(m) === "would-refuse");
  const noted = [...forbidden, ...wouldRefuse];
  // The current value may itself be forbidden (the policy or a connector's class changed after the agent was
  // configured): it stays selected, with a warning (a soft note in `report`); saving is not blocked here, the
  // API judges.
  const currentForbidden = spec.model ? forbidden.find((m) => m.model_name === spec.model) : undefined;
  const currentNoted = spec.model ? noted.find((m) => m.model_name === spec.model) : undefined;
  const backends = useQuery({
    queryKey: ["platform-backends"],
    queryFn: () => api.backends(),
    retry: false,
  });
  const images = useQuery({
    queryKey: ["platform-agent-images"],
    queryFn: () => api.agentImages(),
    retry: false,
  });
  const connectors = useQuery({
    queryKey: ["org-connectors", org, "mcp"],
    queryFn: () => api.orgConnectors(org, { kind: "mcp", limit: 200 }),
    select: (page) => page.items,
    retry: false,
  });
  const library = useQuery({
    queryKey: ["skills", org],
    queryFn: () => api.skills(org),
  });
  const registry = useQuery({
    queryKey: ["agents", org],
    queryFn: () => api.agents(org),
    enabled: mode.kind === "create",
    retry: false,
  });
  const knownTags = [
    ...new Set((registry.data ?? []).flatMap((a) => a.tags ?? [])),
  ].sort();
  // The organisation's network ceiling flags a host before the API refuses it; a member who cannot read it sees no flag.
  const ceiling = useQuery({
    queryKey: ["policy-ceiling", org],
    queryFn: () => api.policyCeiling(org),
    retry: false,
  });
  const bases = useQuery({
    queryKey: ["knowledge", org],
    queryFn: () => api.knowledgeBases(org),
    retry: false,
  });
  const globalMemories = useQuery({
    queryKey: ["memories", org, "global"],
    queryFn: () => api.memories(org, { scope: "global" }),
    retry: false,
  });
  const projectMemories = useQuery({
    queryKey: ["memories", org, "project"],
    queryFn: () => api.memories(org, { scope: "project" }),
    retry: false,
  });

  const mcpConnectors = connectors.data ?? [];
  const set = (patch: Partial<AgentSpec>) =>
    setSpec((s) => ({ ...s, ...patch }));
  const creating = mode.kind === "create";
  const problem = creating ? slugProblem(slug, t) : null;
  // What the form held when it opened decides which sections start open.
  const [opened] = useState(() => openByDefault(spec));
  const summaries = sectionSummaries(spec, t);
  const kind = runtimeKind(spec);
  const code = spec.runtime?.kind === "code" ? spec.runtime : null;
  const setCode = (patch: Partial<CodeRuntime>) =>
    setSpec((s) =>
      s.runtime?.kind === "code"
        ? { ...s, runtime: { ...s.runtime, ...patch } }
        : s,
    );
  const setKind = (next: RuntimeKind) =>
    setSpec((s) => {
      const { runtime: _previous, ...rest } = s;
      void _previous;
      return next === "code"
        ? {
            ...rest,
            backend: null,
            runtime: {
              kind: "code",
              image: "",
              command: [],
              api_format: "openai",
            },
          }
        : rest;
    });

  const changes =
    mode.kind === "version" ? diffSpecs(start, cleanSpec(spec)) : [];

  async function submit(
    lifecycle: "active" | "draft" = "active",
    onTopOf?: number,
  ) {
    setError(null);
    setFailing([]);
    if (
      kind === "code" &&
      (!code?.image || !(code.command ?? []).some((a) => a.trim()))
    ) {
      setError(t("agents.builder.codeNeeds"));
      return;
    }
    setStale(null);
    setBusy(true);
    try {
      if (mode.kind === "create") {
        const agent = await api.createAgent(org, {
          slug,
          kind: "internal",
          display_name: name || slug,
          description: description.trim() || null,
          ...(tags.length > 0 ? { tags } : {}),
          spec: cleanSpec(spec),
          lifecycle,
          ...(scope
            ? { scope, project: scope === "project" ? projectChoice : null }
            : {}),
          ...(scope && scope !== "personal" && viaTesting
            ? {
                release_policy: {
                  on_publish: "candidate" as const,
                  stable: { require_candidate: true },
                },
              }
            : {}),
        });
        await client.invalidateQueries({ queryKey: ["agents", org] });
        onDone?.(
          lifecycle === "draft"
            ? t("agents.builder.registeredDraft", {
                name: agent.display_name,
                version: agent.latest_version,
              })
            : t("agents.builder.registered", {
                name: agent.display_name,
                version: agent.latest_version,
              }),
        );
        onCreated?.(agent);
      } else {
        const published = await api.publishAgentVersionWithMessage(
          org,
          mode.agent.slug,
          {
            spec: cleanSpec(spec),
            message: message.trim(),
            base_version: onTopOf ?? base,
          },
        );
        onDone?.(
          t("agents.builder.keepPinned", {
            sentence: publishedSentence(published, mode.agent, t),
          }),
        );
        await client.invalidateQueries({
          queryKey: ["agent", org, mode.agent.slug],
        });
        await client.invalidateQueries({ queryKey: ["agents", org] });
      }
    } catch (cause) {
      if (
        cause instanceof ApiError &&
        cause.problem.code === "stale_base" &&
        cause.problem.latest_version != null
      ) {
        // The form keeps its content: the author compares, then publishes on top on purpose.
        setStale({
          latest: cause.problem.latest_version,
          author: cause.problem.latest_author ?? null,
        });
        return;
      }
      setError(refusalSentence(cause, t));
      // A failing eval names its case (S32-03): the publication is refused, the case said.
      const errors =
        cause instanceof ApiError
          ? ((cause.problem.errors ?? []) as {
              loc?: unknown[];
              msg?: string;
            }[])
          : [];
      setFailing(
        errors
          .filter((e) => Array.isArray(e.loc) && e.loc[0] === "evals")
          .map((e) => `${String(e.loc![1])}: ${e.msg ?? ""}`),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_26rem]"
      data-testid="agent-builder"
    >
      <form
        className="min-w-0 space-y-4"
        aria-label={
          creating
            ? t("agents.newAgent.title")
            : t("agents.builder.newVersionOf", {
                name: mode.agent.display_name,
              })
        }
        onSubmit={(event) => {
          event.preventDefault();
          if (
            !busy &&
            !(creating && (!slug || problem)) &&
            (creating || message.trim())
          )
            void submit("active");
        }}
      >
        {creating && (
          <Section title={t("agents.builder.basics")}>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={t("agents.common.name")}>
                {(id) => (
                  <Input
                    id={id}
                    value={name}
                    onChange={(e) => {
                      setName(e.target.value);
                      if (!slugTouched) setSlug(slugFromName(e.target.value));
                    }}
                  />
                )}
              </Field>
              <Field
                label={t("agents.builder.slug")}
                hint={problem ?? t("agents.builder.slugHint")}
              >
                {(id) => (
                  <Input
                    id={id}
                    value={slug}
                    onChange={(e) => {
                      setSlugTouched(true);
                      setSlug(e.target.value);
                    }}
                    aria-invalid={problem ? true : undefined}
                    required
                  />
                )}
              </Field>
            </div>
            {scopes && scopes.options.length > 0 && scope && (
              <div className="grid gap-3 sm:grid-cols-2">
                <Field
                  label={t("agents.governance.scope")}
                  hint={scopeHint(scope, t)}
                >
                  {(id) => (
                    <Select
                      id={id}
                      value={scope}
                      onChange={(e) =>
                        setScope(
                          e.target.value as "org" | "project" | "personal",
                        )
                      }
                    >
                      {scopes.options.map((s) => (
                        <option key={s} value={s}>
                          {scopeLabel(s, undefined, t)}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                {scope === "project" && (
                  <Field label={t("agents.trial.project")}>
                    {(id) => (
                      <ProjectPicker
                        id={id}
                        org={org}
                        always
                        only={scopes.projects}
                        value={projectChoice}
                        onChange={setProject}
                      />
                    )}
                  </Field>
                )}
              </div>
            )}
            <Field
              label={t("agents.common.description")}
              hint={t("agents.details.descriptionHint")}
            >
              {(id) => (
                <Textarea
                  id={id}
                  rows={3}
                  maxLength={4000}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                />
              )}
            </Field>
            <TagEditor
              value={tags}
              onChange={setTags}
              suggestions={knownTags}
            />
            <InstructionsField spec={spec} set={set} />
          </Section>
        )}
        {!creating && (
          <Section title={t("agents.definition.instructions")}>
            <InstructionsField spec={spec} set={set} />
          </Section>
        )}

        <Disclosure
          title={t("agents.definition.modelRuntime")}
          summary={summaries.model}
          defaultOpen={opened.model}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <Field
              label={t("agents.builtin.model")}
              hint={t("agents.builder.modelHint")}
            >
              {(id) => (
                <>
                <div
                  className="flex items-center gap-2"
                  data-testid="builder-model"
                >
                  {/* A native <option> cannot hold a mark: the chosen model's provider shows beside the select (ADR 0259). */}
                  <ModelMark
                    model={spec.model}
                    provider={
                      (models.data ?? []).find(
                        (m) => m.model_name === spec.model,
                      )?.provider
                    }
                    size="md"
                  />
                  <Select
                    id={id}
                    value={spec.model ?? ""}
                    onChange={(e) => set({ model: e.target.value || null })}
                    aria-describedby={
                      currentNoted
                        ? `${id}-refusal-current`
                        : noted.length > 0
                          ? `${id}-forbidden`
                          : undefined
                    }
                    aria-invalid={currentForbidden ? true : undefined}
                  >
                    <option value="">
                      {t("agents.builder.projectProfile")}
                    </option>
                    <optgroup label={t("agents.builder.profiles")}>
                      {MODEL_PROFILES.map((p) => (
                        <option key={p} value={`profile:${p}`}>
                          profile:{p}
                        </option>
                      ))}
                    </optgroup>
                    {(models.data ?? []).length > 0 && (
                      <optgroup label={t("agents.builder.models")}>
                        {(models.data ?? []).map((m) =>
                          verdict(m) === "refuse" ? (
                            // Listed in its place, never selectable; the reason is under the field.
                            <option
                              key={m.model_name}
                              value={m.model_name}
                              disabled
                              title={m.refusal ?? undefined}
                            >
                              {m.display_name || m.model_name}
                              {t("agents.model.notAllowedSuffix")}
                            </option>
                          ) : (
                            // `report`: still selectable, its note under the field; `off`: nothing at all.
                            <option
                              key={m.model_name}
                              value={m.model_name}
                              title={verdict(m) === "would-refuse" ? (m.refusal ?? undefined) : undefined}
                            >
                              {m.display_name || m.model_name}
                            </option>
                          ),
                        )}
                      </optgroup>
                    )}
                    {spec.model &&
                      !spec.model.startsWith("profile:") &&
                      !(models.data ?? []).some(
                        (m) => m.model_name === spec.model,
                      ) && (
                        <option value={spec.model}>
                          {t("agents.builder.disabledByOrg", {
                            model: spec.model,
                          })}
                        </option>
                      )}
                  </Select>
                </div>
                {currentNoted && (
                  <ModelRefusal
                    id={`${id}-refusal-current`}
                    current
                    soft={!currentForbidden}
                    model={currentNoted.model_name}
                    refusal={currentNoted.refusal}
                  />
                )}
                {noted.length > 0 && (
                  <details data-testid="builder-model-forbidden" className="text-xs">
                    <summary id={`${id}-forbidden`} className="cursor-pointer text-ink-muted">
                      {t(
                        forbidden.length > 0 ? "agents.model.notAllowedCount" : "agents.model.wouldBeRefusedCount",
                        { count: noted.length },
                      )}
                    </summary>
                    <ul className="mt-1 space-y-1.5">
                      {noted.map((m) => (
                        <li key={m.model_name}>
                          <span className="font-mono" data-verbatim>
                            {m.display_name || m.model_name}
                          </span>
                          <ModelRefusal
                            id={`${id}-refusal-${m.model_name}`}
                            model={m.model_name}
                            refusal={m.refusal}
                            soft={verdict(m) === "would-refuse"}
                          />
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
                </>
              )}
            </Field>
            <Field
              label={t("agents.builder.effort")}
              hint={t("agents.builder.effortHint")}
            >
              {(id) => (
                <EffortSelect
                  id={id}
                  value={spec.effort ?? "auto"}
                  onChange={(effort) =>
                    set({ effort: effort === "auto" ? null : effort })
                  }
                />
              )}
            </Field>
            <Field
              label={t("agents.definition.runtime")}
              hint={t("agents.builder.runtimeHint")}
            >
              {(id) => (
                <Select
                  id={id}
                  value={kind}
                  onChange={(e) => setKind(e.target.value as RuntimeKind)}
                >
                  {(Object.keys(RUNTIME_LABELS) as RuntimeKind[]).map((k) => (
                    <option key={k} value={k}>
                      {t(RUNTIME_LABELS[k])}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            {kind === "code" && (
              <div className="flex items-center gap-2 sm:col-span-2">
                <ProcedurePanel
                  target="agent:code"
                  autoOpen={mode.kind === "create"}
                />
              </div>
            )}
            {kind === "acp" ? (
              <Field
                label={t("agents.definition.backend")}
                hint={t("agents.builder.backendHint")}
              >
                {(id) =>
                  (backends.data ?? []).length > 0 ? (
                    <Select
                      id={id}
                      value={spec.backend ?? ""}
                      onChange={(e) => set({ backend: e.target.value || null })}
                    >
                      <option value="">
                        {t("agents.builder.projectDefault")}
                      </option>
                      {(backends.data ?? []).map((b) => (
                        <option
                          key={b.name}
                          value={b.name}
                          disabled={!b.enabled}
                        >
                          {b.name}
                          {b.enabled ? "" : t("agents.builder.disabled")}
                        </option>
                      ))}
                    </Select>
                  ) : (
                    <Input
                      id={id}
                      value={spec.backend ?? ""}
                      onChange={(e) => set({ backend: e.target.value || null })}
                      placeholder="claude-code"
                    />
                  )
                }
              </Field>
            ) : (
              <>
                <Field
                  label={t("agents.runtimeForm.image")}
                  hint={
                    (images.data ?? []).length > 0
                      ? t("agents.builder.imageHint")
                      : t("agents.builder.noImage")
                  }
                >
                  {(id) => (
                    <Select
                      id={id}
                      value={code?.image ?? ""}
                      onChange={(e) => setCode({ image: e.target.value })}
                    >
                      <option value="">
                        {t("agents.builder.chooseImage")}
                      </option>
                      {(images.data ?? []).map((img) => (
                        <option key={img.name} value={img.name}>
                          {img.name}
                          {img.digest_pinned
                            ? ""
                            : ` (${t("agents.definition.notPinnedDigest")})`}
                        </option>
                      ))}
                      {code?.image &&
                        !(images.data ?? []).some(
                          (img) => img.name === code.image,
                        ) && (
                          <option value={code.image}>
                            {t("agents.builder.unknownImage", {
                              image: code.image,
                            })}
                          </option>
                        )}
                    </Select>
                  )}
                </Field>
                <Field
                  label={t("agents.builder.command")}
                  hint={t("agents.builder.commandHint")}
                >
                  {(id) => (
                    <Textarea
                      id={id}
                      className="font-mono text-xs"
                      rows={3}
                      placeholder={"python\n-m\nmy_agent"}
                      value={(code?.command ?? []).join("\n")}
                      onChange={(e) =>
                        setCode({ command: e.target.value.split("\n") })
                      }
                    />
                  )}
                </Field>
                <Field
                  label={t("agents.builder.modelApi")}
                  hint={t("agents.builder.modelApiHint")}
                >
                  {(id) => (
                    <Select
                      id={id}
                      value={code?.api_format ?? "openai"}
                      onChange={(e) =>
                        setCode({
                          api_format: e.target.value as "openai" | "anthropic",
                        })
                      }
                    >
                      <option value="openai">
                        {t("agents.builder.openaiCompatible")}
                      </option>
                      <option value="anthropic">Anthropic</option>
                    </Select>
                  )}
                </Field>
              </>
            )}
          </div>
        </Disclosure>

        <WorkspaceSection
          spec={spec}
          set={set}
          summary={summaries.workspace}
          defaultOpen={opened.workspace}
        />

        <SkillsSection
          library={library.data ?? []}
          spec={spec}
          set={set}
          summary={summaries.skills}
          defaultOpen={opened.skills}
        />

        <McpSection
          connectors={mcpConnectors}
          spec={spec}
          set={set}
          summary={summaries.tools}
          defaultOpen={opened.tools}
        />

        <NetworkSection
          spec={spec}
          set={set}
          ceiling={
            ((ceiling.data?.ceiling ?? {}) as { network?: CeilingNetwork })
              .network
          }
          summary={summaries.network}
          defaultOpen={opened.network}
        />

        <KnowledgeSection
          bases={bases.data ?? []}
          spec={spec}
          set={set}
          summary={summaries.knowledge}
          defaultOpen={opened.knowledge}
        />

        <Disclosure
          title={t("agents.builtin.memory")}
          summary={summaries.memory}
          defaultOpen={opened.memory}
        >
          <MemoryBindingsEditor
            value={effectiveBindings(spec)}
            onChange={(memories) => set({ memories })}
            options={{
              global: globalMemories.data ?? [],
              project: projectMemories.data ?? [],
            }}
          />
        </Disclosure>

        <Disclosure
          title={t("agents.composition.limits")}
          summary={summaries.limits}
          defaultOpen={opened.limits}
        >
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Field label={t("agents.definition.maxTurns")}>
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={1}
                  max={1000}
                  value={spec.limits?.max_turns ?? ""}
                  onChange={(e) =>
                    set({
                      limits: {
                        ...spec.limits,
                        max_turns: numberOrNull(e.target.value),
                      },
                    })
                  }
                />
              )}
            </Field>
            <Field label={t("agents.definition.maxMinutes")}>
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={1}
                  max={480}
                  value={spec.limits?.max_minutes ?? ""}
                  onChange={(e) =>
                    set({
                      limits: {
                        ...spec.limits,
                        max_minutes: numberOrNull(e.target.value),
                      },
                    })
                  }
                />
              )}
            </Field>
            <Field label={t("agents.builder.budgetRun")}>
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={0}
                  step="0.1"
                  value={spec.budget?.run_usd ?? ""}
                  onChange={(e) =>
                    set({
                      budget: {
                        ...spec.budget,
                        run_usd: numberOrNull(e.target.value),
                      },
                    })
                  }
                />
              )}
            </Field>
            <Field label={t("agents.builder.budgetDay")}>
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={0}
                  step="0.5"
                  value={spec.budget?.daily_usd ?? ""}
                  onChange={(e) =>
                    set({
                      budget: {
                        ...spec.budget,
                        daily_usd: numberOrNull(e.target.value),
                      },
                    })
                  }
                />
              )}
            </Field>
            <Field label={t("agents.builder.budgetMonth")}>
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={0}
                  step="1"
                  value={spec.budget?.monthly_usd ?? ""}
                  onChange={(e) =>
                    set({
                      budget: {
                        ...spec.budget,
                        monthly_usd: numberOrNull(e.target.value),
                      },
                    })
                  }
                />
              )}
            </Field>
          </div>
        </Disclosure>

        <Disclosure
          title={t("agents.definition.evalSuite")}
          summary={summaries.evals}
          defaultOpen={opened.evals || failing.length > 0}
        >
          <EvalSuiteEditor
            cases={spec.evals ?? []}
            onChange={(evals) => set({ evals })}
          />
        </Disclosure>
        {creating && scope && scope !== "personal" && (
          <Disclosure
            title={t("agents.builder.release")}
            summary={
              viaTesting
                ? t("agents.builder.throughTesting")
                : t("agents.builder.straight")
            }
            id="release-section"
          >
            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                checked={viaTesting}
                onChange={(e) => setViaTesting(e.target.checked)}
                className="mt-1"
              />
              <span>
                {t("agents.builder.releaseThroughTesting")}
                <span className="block text-xs text-ink-muted">
                  {t("agents.builder.releaseHint")}
                </span>
              </span>
            </label>
          </Disclosure>
        )}

        {error && <ErrorNote>{error}</ErrorNote>}
        {failing.length > 0 && (
          <ul
            className="space-y-1 text-sm text-failed-ink"
            aria-label={t("agents.builder.failingEvals")}
            data-testid="failing-evals"
          >
            {failing.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        )}

        <div
          className="sticky bottom-0 z-10 flex flex-wrap items-center gap-3 border-t border-line bg-surface/95 py-3 backdrop-blur-sm"
          data-testid="action-bar"
        >
          {creating ? (
            <>
              <Button
                type="submit"
                tone="primary"
                disabled={busy || !slug || problem !== null}
              >
                {t("agents.builder.createActivate")}
              </Button>
              <Button
                type="button"
                disabled={busy || !slug || problem !== null}
                onClick={() => void submit("draft")}
              >
                {t("agents.runtimeForm.saveDraft")}
              </Button>
              {onBack && (
                <Button type="button" onClick={onBack}>
                  {t("agents.builder.back")}
                </Button>
              )}
            </>
          ) : (
            <>
              <div className="min-w-[16rem] flex-1">
                <label
                  htmlFor="revision-message"
                  className="block text-xs text-ink-muted"
                >
                  {t("agents.builder.whatChanged")}
                </label>
                <Input
                  id="revision-message"
                  value={message}
                  maxLength={MAX_MESSAGE}
                  placeholder={t("agents.builder.messagePlaceholder")}
                  aria-describedby="revision-message-count"
                  onChange={(e) => setMessage(e.target.value)}
                />
                <span
                  id="revision-message-count"
                  className="text-xs text-ink-muted"
                >
                  {t("agents.builder.count", {
                    count: message.length,
                    max: MAX_MESSAGE,
                  })}
                </span>
              </div>
              <Button
                type="submit"
                tone="primary"
                disabled={busy || !message.trim()}
              >
                {t("agents.builder.publish", {
                  version: mode.agent.latest_version + 1,
                })}
              </Button>
              {onCancel &&
                (discarding ? (
                  <span className="inline-flex items-center gap-2 text-sm">
                    {changes.length === 1
                      ? t("agents.builder.discardOne")
                      : t("agents.builder.discardMany", {
                          count: changes.length,
                        })}
                    <Button size="sm" tone="danger" onClick={onCancel}>
                      {t("agents.builder.discard")}
                    </Button>
                    <Button size="sm" onClick={() => setDiscarding(false)}>
                      {t("agents.builder.keepEditing")}
                    </Button>
                  </span>
                ) : (
                  <Button
                    onClick={() =>
                      changes.length > 0 ? setDiscarding(true) : onCancel()
                    }
                  >
                    {t("agents.builder.discard")}
                  </Button>
                ))}
            </>
          )}
        </div>
        {stale && mode.kind === "version" && (
          <div
            role="alert"
            className="space-y-2 rounded-md border border-line p-3 text-sm"
            data-testid="stale-base"
          >
            <p>
              {stale.author
                ? t("agents.builder.staleBy", {
                    latest: stale.latest,
                    author: stale.author,
                    base,
                  })
                : t("agents.builder.stale", { latest: stale.latest, base })}
            </p>
            <div className="flex flex-wrap items-center gap-3">
              <a
                href={`/agents/${mode.agent.slug}?tab=history&compare=${base}..${stale.latest}`}
                target="_blank"
                rel="noreferrer"
                className="underline"
              >
                {t("agents.builder.compare", { base, latest: stale.latest })}
                <span className="sr-only">{t("agents.builder.newTab")}</span>
              </a>
              <Button
                size="sm"
                disabled={busy}
                onClick={() => {
                  setBase(stale.latest);
                  void submit("active", stale.latest);
                }}
              >
                {t("agents.builder.onTop", { version: stale.latest })}
              </Button>
            </div>
          </div>
        )}
      </form>

      <aside
        className="min-w-0 space-y-3 xl:sticky xl:top-16 xl:max-h-[calc(100dvh-5rem)] xl:overflow-y-auto"
        aria-label={t("agents.builder.sideLabel")}
        data-testid="side-panel"
      >
        <h2 className="sr-only">{t("agents.builder.trialCosts")}</h2>
        <div
          role="tablist"
          aria-label={t("agents.builder.sidePanel")}
          className="flex gap-6 border-b border-line"
        >
          {(
            [
              ["try", t("agents.trial.tryIt")],
              ["costs", t("agents.builder.costsTab")],
              ...(creating
                ? []
                : ([
                    [
                      "changes",
                      t("agents.builder.changesTab", { count: changes.length }),
                    ],
                  ] as const)),
            ] as ReadonlyArray<readonly [typeof panel, string]>
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              id={`builder-tab-${id}`}
              aria-selected={panel === id}
              aria-controls={`builder-panel-${id}`}
              className={tabClasses(panel === id)}
              onClick={() => setPanel(id)}
            >
              {label}
            </button>
          ))}
        </div>
        {/* Both panels stay mounted: a trial under way is not lost when one looks at the costs. */}
        <div
          role="tabpanel"
          id="builder-panel-try"
          aria-labelledby="builder-tab-try"
          hidden={panel !== "try"}
        >
          <TrialBench
            spec={cleanSpec(spec)}
            agent={mode.kind === "version" ? mode.agent.slug : undefined}
            initialSample={initialSample}
          />
        </div>
        {!creating && (
          <div
            role="tabpanel"
            id="builder-panel-changes"
            aria-labelledby="builder-tab-changes"
            hidden={panel !== "changes"}
          >
            <ChangeList
              changes={changes}
              empty={t("agents.builder.nothingChanged")}
            />
          </div>
        )}
        <div
          role="tabpanel"
          id="builder-panel-costs"
          aria-labelledby="builder-tab-costs"
          hidden={panel !== "costs"}
        >
          <BuilderSummary
            spec={spec}
            models={models.data ?? []}
            connectors={mcpConnectors}
            library={library.data ?? []}
            bases={bases.data ?? []}
            memories={[
              ...(globalMemories.data ?? []),
              ...(projectMemories.data ?? []),
            ]}
          />
        </div>
      </aside>
    </div>
  );
}

function InstructionsField({
  spec,
  set,
}: {
  spec: AgentSpec;
  set: (patch: Partial<AgentSpec>) => void;
}) {
  const { t } = useMessages();
  return (
    <div className="space-y-2">
      <Field
        label={t("agents.definition.instructions")}
        hint={t("agents.builder.instructionsHint")}
      >
        {(id) => (
          <Textarea
            id={id}
            className="font-mono text-xs"
            rows={14}
            value={spec.instructions ?? ""}
            onChange={(e) => set({ instructions: e.target.value })}
          />
        )}
      </Field>
      <LanguageField spec={spec} set={set} />
      <Disclosure
        title={t("agents.builder.variables")}
        className="border-0"
        id="template-variables"
      >
        <p className="text-xs text-ink-muted">
          {t("agents.builder.varsA")} <code>ticket</code>, <code>spec</code>,{" "}
          <code>plan_markdown</code>, <code>inputs</code>,{" "}
          <code>allowed_paths</code>, <code>context</code>{" "}
          {t("agents.builder.and")} <code>project</code>
          {t("agents.builder.varsB")}
        </p>
      </Disclosure>
    </div>
  );
}

/**
 * The language a person reads the agent's output in: its summary, its documents, its questions and
 * findings. The platform's frame asks for it; the result's keys and values stay as the contract says.
 */
function LanguageField({
  spec,
  set,
}: {
  spec: AgentSpec;
  set: (patch: Partial<AgentSpec>) => void;
}) {
  const { t } = useMessages();
  const current = spec.language || "";
  const known = LANGUAGES.some(([tag]) => tag === current);
  return (
    <Field
      label={t("agents.builder.outputLanguage")}
      hint={t("agents.builder.outputLanguageHint")}
    >
      {(id) => (
        <Select
          id={id}
          value={current}
          onChange={(e) => set({ language: e.target.value || null })}
        >
          <option value="">{t("agents.builder.defaultEnglish")}</option>
          {LANGUAGES.filter(([tag]) => tag !== "en").map(([tag]) => (
            <option key={tag} value={tag}>
              {languageLabel(tag)}
            </option>
          ))}
          {current && !known && (
            <option value={current}>{languageLabel(current)}</option>
          )}
        </Select>
      )}
    </Field>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="space-y-3 rounded-md border border-line p-4">
      <legend className="px-1 text-sm font-semibold text-ink">{title}</legend>
      {children}
    </fieldset>
  );
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: ReactNode;
  children: (id: string) => ReactNode;
}) {
  const id = useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-xs text-ink-muted">
        {label}
      </label>
      {children(id)}
      {hint && <p className="text-xs text-ink-muted">{hint}</p>}
    </div>
  );
}

function SkillsSection({
  library,
  spec,
  set,
  summary,
  defaultOpen,
}: {
  library: Skill[];
  spec: AgentSpec;
  set: (patch: Partial<AgentSpec>) => void;
  summary: string;
  defaultOpen: boolean;
}) {
  const { t } = useMessages();
  const [adding, setAdding] = useState("");
  const [version, setVersion] = useState("");
  const carried = spec.skills ?? [];
  const chosen = library.find((s) => s.slug === adding);
  return (
    <Disclosure
      title={t("agents.composition.skills")}
      summary={summary}
      defaultOpen={defaultOpen}
    >
      <div data-testid="version-skills" className="space-y-2">
        {carried.length === 0 ? (
          <p className="text-xs text-ink-muted">
            {t("agents.builder.noSkill")}
          </p>
        ) : (
          <ul className="flex flex-wrap gap-2">
            {carried.map((s) => (
              <li
                key={s.slug}
                className="inline-flex items-center gap-1 rounded border border-line px-2 py-0.5 text-xs"
              >
                <span className="font-mono">
                  {s.slug}
                  {s.version ? `@${s.version}` : t("agents.builder.latest")}
                </span>
                <button
                  type="button"
                  className="ml-1 text-ink-muted hover:text-ink"
                  onClick={() =>
                    set({ skills: carried.filter((c) => c.slug !== s.slug) })
                  }
                >
                  {t("agents.memory.remove")}
                  <span className="sr-only"> {s.slug}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap items-end gap-2">
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("agents.builder.addSkill")}
            </span>
            <Select
              value={adding}
              onChange={(e) => {
                setAdding(e.target.value);
                setVersion("");
              }}
            >
              <option value="">—</option>
              {library
                .filter((s) => !carried.some((c) => c.slug === s.slug))
                .map((s) => (
                  <option
                    key={s.slug}
                    value={s.slug}
                    disabled={!skillUsable(s)}
                  >
                    {s.slug}
                    {skillUsable(s) ? "" : ` (${s.status.replace(/_/g, " ")})`}
                  </option>
                ))}
            </Select>
          </label>
          {chosen && (
            <label className="flex min-w-0 flex-col gap-1">
              <span className="text-xs text-ink-muted">
                {t("agents.definition.version")}
              </span>
              <Select
                value={version}
                onChange={(e) => setVersion(e.target.value)}
              >
                <option value="">{t("agents.builder.latestEachRun")}</option>
                {Array.from(
                  { length: chosen.latest_version },
                  (_, i) => chosen.latest_version - i,
                ).map((v) => (
                  <option key={v} value={v}>
                    {t("agents.builder.pinnedVersion", { version: v })}
                  </option>
                ))}
              </Select>
            </label>
          )}
          <Button
            size="sm"
            disabled={!chosen || !skillUsable(chosen)}
            onClick={() => {
              if (!chosen) return;
              set({
                skills: [
                  ...carried,
                  version
                    ? { slug: chosen.slug, version: Number(version) }
                    : { slug: chosen.slug },
                ],
              });
              setAdding("");
              setVersion("");
            }}
          >
            {t("agents.agentPage.attach")}
          </Button>
        </div>
        <p className="text-xs text-ink-muted">
          {t("agents.builder.notInstalled")}{" "}
          <Link href="/skills/library" className="underline">
            {t("agents.builder.browseSkills")}
          </Link>
          .
        </p>
      </div>
    </Disclosure>
  );
}

function McpSection({
  connectors,
  spec,
  set,
  summary,
  defaultOpen,
}: {
  connectors: OrgConnector[];
  spec: AgentSpec;
  set: (patch: Partial<AgentSpec>) => void;
  summary: string;
  defaultOpen: boolean;
}) {
  const { t } = useMessages();
  const servers = spec.mcp_servers ?? [];
  const [adding, setAdding] = useState("");
  const update = (index: number, tools: ToolGrant[]) =>
    set({
      mcp_servers: servers.map((s, i) => (i === index ? { ...s, tools } : s)),
    });
  return (
    <Disclosure
      title={t("agents.builder.toolsMcp")}
      summary={summary}
      defaultOpen={defaultOpen}
    >
      <ToolSources spec={spec} set={set} />
      <p className="text-xs text-ink-muted">
        {t("agents.builder.mcpIntroA")} <code>search_*</code>
        {t("agents.builder.mcpIntroB")}
      </p>
      <ul className="space-y-3" data-testid="mcp-servers">
        {servers.map((server, index) => (
          <li
            key={server.connector}
            className="space-y-1 rounded border border-line p-3"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-sm">{server.connector}</span>
              <Button
                size="sm"
                onClick={() =>
                  set({ mcp_servers: servers.filter((_, i) => i !== index) })
                }
              >
                {t("agents.memory.remove")}
                <span className="sr-only"> {server.connector}</span>
              </Button>
            </div>
            <label className="block space-y-1">
              <span className="text-xs text-ink-muted">
                {t("agents.builder.toolPatterns", {
                  server: server.connector ?? "",
                })}
              </span>
              <Input
                defaultValue={grantNames(server.tools).join(", ")}
                onChange={(e) =>
                  update(
                    index,
                    keepBounds(server.tools, parseTools(e.target.value)),
                  )
                }
                placeholder="track_*, search_orders"
                className="font-mono"
              />
            </label>
            {(server.tools ?? []).length === 0 && (
              <p
                className="text-xs text-warn"
                data-testid={`no-tool-${server.connector}`}
              >
                {t("agents.builder.opensNoTool", { what: noToolLabel() })}
              </p>
            )}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex min-w-0 flex-col gap-1">
          <span className="text-xs text-ink-muted">
            {t("agents.builder.addServer")}
          </span>
          <Select value={adding} onChange={(e) => setAdding(e.target.value)}>
            <option value="">—</option>
            {connectors
              .filter((c) => !servers.some((s) => s.connector === c.name))
              .map((c) => (
                <option key={c.name} value={c.name}>
                  {c.name}
                </option>
              ))}
          </Select>
        </label>
        <Button
          size="sm"
          disabled={!adding}
          onClick={() => {
            set({
              mcp_servers: [...servers, { connector: adding, tools: [] }],
            });
            setAdding("");
          }}
        >
          {t("agents.builder.add")}
        </Button>
      </div>
      {connectors.length === 0 && (
        <p className="text-xs text-ink-muted">
          {t("agents.builder.noConnector")}{" "}
          <Link href="/connectors/mcp-servers" className="underline">
            {t("agents.builder.theLibrary")}
          </Link>
          .
        </p>
      )}
    </Disclosure>
  );
}

/**
 * One tool source, closed or left to the project (ADR 0127): "inherit" leaves the field absent, "only
 * these" writes the list the author gives, possibly empty (nothing from that source).
 */
function SourceChoice({
  id,
  label,
  hint,
  named,
  onChange,
  children,
}: {
  id: string;
  label: string;
  hint: string;
  named: string[] | null | undefined;
  onChange: (value: string[] | undefined) => void;
  children: (named: string[]) => ReactNode;
}) {
  const { t } = useMessages();
  const closed = named != null;
  return (
    <div
      className="space-y-1 rounded border border-line p-3"
      data-testid={`tool-source-${id}`}
    >
      <Field label={label} hint={hint}>
        {(fieldId) => (
          <Select
            id={fieldId}
            value={closed ? "only" : "inherit"}
            onChange={(e) =>
              onChange(e.target.value === "only" ? [] : undefined)
            }
          >
            <option value="inherit">{t("agents.builder.inherit")}</option>
            <option value="only">{t("agents.builder.onlyThese")}</option>
          </Select>
        )}
      </Field>
      {closed && children(named)}
      {closed && named.length === 0 && (
        <p
          className="text-xs text-warn"
          data-testid={`tool-source-${id}-empty`}
        >
          {t("agents.builder.emptySource")}
        </p>
      )}
    </div>
  );
}

/** The sources of a version's tools besides its MCP servers: the deployment catalogue, extensions, the governed web tools. */
function ToolSources({
  spec,
  set,
}: {
  spec: AgentSpec;
  set: (patch: Partial<AgentSpec>) => void;
}) {
  const { t } = useMessages();
  const tools = spec.tools ?? {};
  const put = (patch: NonNullable<AgentSpec["tools"]>) =>
    set({ tools: { ...tools, ...patch } });
  const web = tools.web ?? [];
  return (
    <div className="space-y-3" data-testid="tool-sources">
      <p className="text-xs text-ink-muted">
        {t("agents.builder.sourcesIntro")}
      </p>
      <SourceChoice
        id="catalogue"
        label={t("agents.builder.catalogueTools")}
        hint={t("agents.builder.catalogueHint")}
        named={tools.catalogue}
        onChange={(catalogue) => put({ catalogue })}
      >
        {(named) => (
          <Input
            aria-label={t("agents.builder.catalogueAria")}
            defaultValue={named.join(", ")}
            onChange={(e) => put({ catalogue: parseTools(e.target.value) })}
            placeholder="read_file, group:git"
            className="font-mono"
          />
        )}
      </SourceChoice>
      <SourceChoice
        id="extensions"
        label={t("agents.builder.extensionTools")}
        hint={t("agents.builder.extensionHint")}
        named={tools.extensions}
        onChange={(extensions) => put({ extensions })}
      >
        {(named) => (
          <Input
            aria-label={t("agents.builder.extensionAria")}
            defaultValue={named.join(", ")}
            onChange={(e) => put({ extensions: parseTools(e.target.value) })}
            placeholder="jira"
            className="font-mono"
          />
        )}
      </SourceChoice>
      <SourceChoice
        id="web"
        label={t("agents.builder.webTools")}
        hint={t("agents.builder.webHint")}
        named={tools.web}
        onChange={(next) =>
          put({ web: next as Array<"fetch" | "search"> | undefined })
        }
      >
        {() => (
          <div className="flex gap-4 text-sm">
            {(["fetch", "search"] as const).map((name) => (
              <label key={name} className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={web.includes(name)}
                  onChange={(e) =>
                    put({
                      web: e.target.checked
                        ? [...web.filter((w) => w !== name), name]
                        : web.filter((w) => w !== name),
                    })
                  }
                />
                {name}
              </label>
            ))}
          </div>
        )}
      </SourceChoice>
    </div>
  );
}

/**
 * The workspace a run of this agent gets (S51-03, ADR 0119). The repository is the project's: the agent
 * only says whether it needs none of it, needs to read it, or edits it.
 */
function WorkspaceSection({
  spec,
  set,
  summary,
  defaultOpen,
}: {
  spec: AgentSpec;
  set: (patch: Partial<AgentSpec>) => void;
  summary: string;
  defaultOpen: boolean;
}) {
  const { t } = useMessages();
  const choices: [Workspace | "default", string][] = [
    [
      "default",
      t("agents.builder.defaultChoice", { label: workspaceLabel("write") }),
    ],
    ["none", workspaceLabel("none")],
    ["read", workspaceLabel("read")],
    ["write", workspaceLabel("write")],
  ];
  const current = spec.workspace ?? "default";
  return (
    <Disclosure
      title={t("agents.definition.workspace")}
      summary={summary}
      defaultOpen={defaultOpen}
    >
      <p className="text-xs text-ink-muted">
        {t("agents.builder.workspaceIntro")}
      </p>
      <fieldset className="space-y-1.5" data-testid="agent-workspace-mode">
        <legend className="text-xs font-medium text-ink-muted">
          {t("agents.gate.repository")}
        </legend>
        {choices.map(([value, label]) => (
          <label key={value} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name="agent-workspace"
              value={value}
              checked={current === value}
              onChange={() =>
                set({ workspace: value === "default" ? null : value })
              }
            />
            {label}
          </label>
        ))}
      </fieldset>
    </Disclosure>
  );
}

/**
 * What the agent may reach on the internet (ADR 0070). It can only narrow the project's and the
 * organisation's network: a host they do not allow refuses the publication (422) and the run.
 */
function NetworkSection({
  spec,
  set,
  ceiling,
  summary,
  defaultOpen,
}: {
  spec: AgentSpec;
  set: (patch: Partial<AgentSpec>) => void;
  ceiling: CeilingNetwork | undefined;
  summary: string;
  defaultOpen: boolean;
}) {
  const { t } = useMessages();
  const network = spec.network ?? {};
  // "Only these hosts" with nothing typed yet is `[]` on the wire, which reads as "No internet": the radio
  // remembers the choice until a host is named.
  const [listing, setListing] = useState(false);
  const mode =
    listing && (network.domains ?? []).length === 0
      ? "listed"
      : networkMode(spec.network);
  const [text, setText] = useState(() => (network.domains ?? []).join("\n"));
  const patch = (next: AgentNetwork) =>
    set({ network: { ...network, ...next } });
  const typed = parseHosts(text);
  const flagged =
    mode === "listed" ? flaggedByCeiling(typed.hosts, ceiling) : [];
  const choose = (value: "project" | "none" | "listed") => {
    setListing(value === "listed");
    if (value === "project") patch({ domains: null });
    else if (value === "none") patch({ domains: [] });
    else patch({ domains: typed.hosts });
  };
  return (
    <Disclosure
      title={t("agents.definition.networkAccess")}
      summary={summary}
      defaultOpen={defaultOpen}
    >
      <p className="text-xs text-ink-muted">
        {t("agents.builder.networkIntro")}
      </p>
      <fieldset className="space-y-1.5" data-testid="agent-network-mode">
        <legend className="text-xs font-medium text-ink-muted">
          {t("agents.builder.hosts")}
        </legend>
        {(
          [
            ["project", "agents.builder.sameAsProject"],
            ["none", "agents.builder.noInternet"],
            ["listed", "agents.builder.onlyHosts"],
          ] as const
        ).map(([value, label]) => (
          <label key={value} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name="agent-network"
              checked={mode === value}
              onChange={() => choose(value)}
            />
            {t(label)}
          </label>
        ))}
      </fieldset>
      {mode === "listed" && (
        <Field
          label={t("agents.builder.allowedHosts")}
          hint={t("agents.builder.allowedHostsHint")}
        >
          {(id) => (
            <Textarea
              id={id}
              rows={4}
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                patch({ domains: parseHosts(e.target.value).hosts });
              }}
              placeholder={"pypi.org\napi.github.com"}
            />
          )}
        </Field>
      )}
      {mode === "listed" &&
        typed.hosts.length === 0 &&
        typed.problems.length === 0 && (
          <p className="text-xs text-ink-muted">
            {t("agents.builder.nameOneHost")}
          </p>
        )}
      {mode === "listed" && typed.problems.length > 0 && (
        <ul
          className="list-disc pl-5 text-xs text-danger-text"
          data-testid="agent-network-problems"
        >
          {typed.problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      )}
      {flagged.length > 0 && (
        <ul
          className="list-disc pl-5 text-xs text-failed-ink"
          data-testid="agent-network-flagged"
        >
          {flagged.map((f) => (
            <li key={f.host}>
              <span className="font-mono">{f.host}</span>: {f.reason}
              {t("agents.builder.wouldBeRefused")}
            </li>
          ))}
        </ul>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label={t("agents.builder.perHost")}
          hint={t("agents.builder.perHostHint")}
        >
          {(id) => (
            <Input
              id={id}
              type="number"
              min={1}
              value={network.per_host_per_minute ?? ""}
              onChange={(e) =>
                patch({
                  per_host_per_minute: e.target.value
                    ? Number(e.target.value)
                    : null,
                })
              }
            />
          )}
        </Field>
        <Field
          label={t("agents.builder.builtinWeb")}
          hint={t("agents.builder.builtinWebHint")}
        >
          {(id) => (
            <Select
              id={id}
              value={network.builtin_web_tools === false ? "off" : ""}
              onChange={(e) =>
                patch({
                  builtin_web_tools: e.target.value === "off" ? false : null,
                })
              }
            >
              <option value="">{t("agents.builder.asPolicy")}</option>
              <option value="off">{t("agents.builder.off")}</option>
            </Select>
          )}
        </Field>
      </div>
    </Disclosure>
  );
}

function KnowledgeSection({
  bases,
  spec,
  set,
  summary,
  defaultOpen,
}: {
  bases: KnowledgeBase[];
  spec: AgentSpec;
  set: (patch: Partial<AgentSpec>) => void;
  summary: string;
  defaultOpen: boolean;
}) {
  const { t } = useMessages();
  const [adding, setAdding] = useState("");
  const read = spec.knowledge ?? [];
  return (
    <Disclosure
      title={t("agents.access.knowledge")}
      summary={summary}
      defaultOpen={defaultOpen}
    >
      <div data-testid="version-bases" className="space-y-2">
        {read.length === 0 ? (
          <p className="text-xs text-ink-muted">{t("agents.builder.noBase")}</p>
        ) : (
          <ul className="flex flex-wrap gap-2">
            {read.map((k) => (
              <li
                key={k.slug}
                className="inline-flex items-center gap-1 rounded border border-line px-2 py-0.5 text-xs"
              >
                <span className="font-mono">{k.slug}</span>
                <button
                  type="button"
                  className="ml-1 text-ink-muted hover:text-ink"
                  onClick={() =>
                    set({ knowledge: read.filter((c) => c.slug !== k.slug) })
                  }
                >
                  {t("agents.memory.remove")}
                  <span className="sr-only"> {k.slug}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap items-end gap-2">
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("agents.builder.addBase")}
            </span>
            <Select value={adding} onChange={(e) => setAdding(e.target.value)}>
              <option value="">—</option>
              {bases
                .filter((b) => !read.some((k) => k.slug === b.slug))
                .map((b) => (
                  <option key={b.slug} value={b.slug}>
                    {b.name} ({b.serving_mode})
                  </option>
                ))}
            </Select>
          </label>
          <Button
            size="sm"
            disabled={!adding}
            onClick={() => {
              set({ knowledge: [...read, { slug: adding }] });
              setAdding("");
            }}
          >
            {t("agents.builder.readIt")}
          </Button>
        </div>
        {bases.length === 0 && (
          <p className="text-xs text-ink-muted">
            {t("agents.builder.noBaseInOrg")}
          </p>
        )}
        <p className="text-xs text-ink-muted">
          {t("agents.builder.notThere")}{" "}
          <a
            href="/knowledge"
            target="_blank"
            rel="noreferrer"
            className="underline"
          >
            {t("agents.builder.createBase")}
          </a>{" "}
          {t("agents.builder.opensNewTab")}
        </p>
      </div>
    </Disclosure>
  );
}

/** What the draft costs and allows, said next to the form (plan item 0). */
export function BuilderSummary({
  spec,
  models,
  connectors,
  library,
  bases = [],
  memories = [],
}: {
  spec: AgentSpec;
  models: UsableModel[];
  connectors: OrgConnector[];
  library: Skill[];
  bases?: KnowledgeBase[];
  memories?: MemoryStore[];
}) {
  const { t } = useMessages();
  const bindings: Binding[] = effectiveBindings(spec);
  const model = models.find((m) => m.model_name === spec.model);
  const servers = spec.mcp_servers ?? [];
  return (
    <section
      className="raised h-fit space-y-4 rounded-md border border-line p-4 text-sm"
      aria-label={t("agents.builder.versionCosts")}
      data-testid="what-it-allows"
    >
      <h3 className="text-sm font-semibold">{t("agents.builder.costsTab")}</h3>
      <div className="space-y-1">
        <h4 className="text-xs font-medium text-ink-muted">
          {t("agents.builtin.model")}
        </h4>
        {!spec.model ? (
          <p>{t("agents.builder.profileDecides")}</p>
        ) : spec.model.startsWith("profile:") ? (
          <p>
            <span className="font-mono">{spec.model}</span>:{" "}
            {t("agents.builder.eachProjectMaps")}
          </p>
        ) : model ? (
          <p>
            <span className="font-mono">{model.model_name}</span>:{" "}
            {model.input_cost_per_1k != null
              ? t("agents.builder.priceIn", {
                  usd: usd(model.input_cost_per_1k),
                })
              : "?"}{" "}
            ·{" "}
            {model.output_cost_per_1k != null
              ? t("agents.builder.priceOut", {
                  usd: usd(model.output_cost_per_1k),
                })
              : "?"}
            {t("agents.builder.per1000")}
            {model.priced_by === "override"
              ? t("agents.builder.orgPrice")
              : "."}
          </p>
        ) : (
          <p>
            <span className="font-mono">{spec.model}</span>:{" "}
            {t("agents.builder.notAModel")}
          </p>
        )}
      </div>
      {spec.runtime?.kind === "code" && (
        <div className="space-y-1" data-testid="runtime-resolved">
          <h4 className="text-xs font-medium text-ink-muted">
            {t("agents.definition.runtime")}
          </h4>
          <p>
            {t("agents.builder.codeRunsIn")}{" "}
            <span className="font-mono">{spec.runtime.image || "…"}</span>
            {t("agents.builder.codeRunsB")}
          </p>
        </div>
      )}
      <div className="space-y-1">
        <h4 className="text-xs font-medium text-ink-muted">
          {t("agents.builder.spending")}
        </h4>
        <p>
          {spec.budget?.run_usd != null
            ? t("agents.builder.runStops", { usd: usd(spec.budget.run_usd) })
            : t("agents.builder.runStopsProject")}
          {spec.budget?.daily_usd != null
            ? t("agents.builder.dailyCap", { usd: usd(spec.budget.daily_usd) })
            : t("agents.builder.noDailyCap")}
          {spec.budget?.monthly_usd != null
            ? t("agents.builder.monthlyAlerts", {
                usd: usd(spec.budget.monthly_usd),
              })
            : ""}
        </p>
        <p>
          {spec.limits?.max_turns != null
            ? t("agents.builder.turns", { count: spec.limits.max_turns })
            : t("agents.builder.roleTurns")}
          ,{" "}
          {spec.limits?.max_minutes != null
            ? t("agents.builder.minutes", { count: spec.limits.max_minutes })
            : t("agents.builder.roleMinutes")}{" "}
          {t("agents.builder.atMost")}
        </p>
      </div>
      <div className="space-y-1">
        <h4 className="text-xs font-medium text-ink-muted">
          {t("agents.composition.skills")}
        </h4>
        <p>
          {(spec.skills ?? []).length === 0
            ? t("agents.access.none")
            : t("agents.builder.skillsLaid", {
                count: (spec.skills ?? []).length,
              })}
        </p>
        {(spec.skills ?? []).some((s) => {
          const found = library.find((l) => l.slug === s.slug);
          return found && !skillUsable(found);
        }) && (
          <p className="text-failed-ink">{t("agents.builder.skillUnusable")}</p>
        )}
      </div>
      <div className="space-y-1" data-testid="resolved-tools">
        <h4 className="text-xs font-medium text-ink-muted">
          {t("agents.mcpClients.tools")}
        </h4>
        {servers.length === 0 ? (
          <p>{t("agents.builder.noServer")}</p>
        ) : (
          servers.map((server) => {
            const connector = connectors.find(
              (c) => c.name === server.connector,
            );
            const reached = reachedOperations(
              connector,
              grantNames(server.tools),
            );
            return (
              <div key={server.connector}>
                <p className="font-mono text-xs">{server.connector}</p>
                {reached.length === 0 ? (
                  <p className="text-xs text-ink-muted">
                    {t("agents.builder.noOperation")}
                  </p>
                ) : (
                  <ul className="text-xs">
                    {reached.map((op) => (
                      <li key={op.name}>
                        <span className="font-mono">{op.name}</span> —{" "}
                        {op.policy === "allowed"
                          ? t("agents.builder.calledFreely")
                          : op.policy === "approval" || op.policy === "after_person" // an agent's call waits under both
                            ? t("agents.builder.asksPerson")
                            : t("agents.common.refusedLower")}
                        {op.price_usd
                          ? t("agents.builder.aCall", {
                              usd: usd(op.price_usd),
                            })
                          : ""}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })
        )}
        <p className="text-xs text-ink-muted">
          {t("agents.builder.brokerNote")}
        </p>
      </div>
      <div className="space-y-1" data-testid="resolved-knowledge">
        <h4 className="text-xs font-medium text-ink-muted">
          {t("agents.access.knowledge")}
        </h4>
        {(spec.knowledge ?? []).length === 0 ? (
          <p>{t("agents.access.none")}</p>
        ) : (
          <ul className="text-xs">
            {(spec.knowledge ?? []).map((k) => {
              const base = bases.find((b) => b.slug === k.slug);
              return (
                <li key={k.slug}>
                  <span className="font-mono">{k.slug}</span> —{" "}
                  {!base
                    ? t("agents.builder.notABase")
                    : t("agents.builder.servedLine", {
                        how:
                          base.serving_mode === "index"
                            ? t("agents.builder.searchedWith")
                            : t("agents.builder.laidReadOnly"),
                        to: servedTo(base, t),
                      })}
                </li>
              );
            })}
          </ul>
        )}
        {(spec.knowledge ?? []).length > 0 && (
          <p className="text-xs text-ink-muted">
            {t("agents.builder.notServed")}
          </p>
        )}
      </div>
      <div className="space-y-1">
        <h4 className="text-xs font-medium text-ink-muted">
          {t("agents.builtin.memory")}
        </h4>
        <div data-testid="resolved-memory">
          {bindings.length === 0 ? (
            <p>{t("agents.builder.noMemory")}</p>
          ) : (
            <>
              <ol className="list-decimal space-y-0.5 pl-5 text-xs">
                {bindings.map((b) => (
                  <li key={labelOf(b)}>
                    {describe(b, memories)} —{" "}
                    {b.mode === "write"
                      ? t("agents.definition.readWritten")
                      : t("agents.definition.readOnly")}
                  </li>
                ))}
              </ol>
              <p className="mt-1 text-xs text-ink-muted">
                {t("agents.builder.inThisOrder")} It{" "}
                {writesTo(bindings, memories)}.
              </p>
            </>
          )}
        </div>
      </div>
    </section>
  );
}

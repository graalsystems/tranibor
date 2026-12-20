// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import {
  Alert,
  Badge,
  Button,
  Card,
  Disclosure,
  Field,
  Select,
  buttonClasses,
} from "@/components/ui";
import { EffortGauge } from "@/components/effort-gauge";
import { ModelLabel } from "@/components/model-label";
import { normalizeSpec } from "@/lib/agent-diff";
import { effortOf } from "@/lib/effort";
import { groupBySize, resolveModel } from "@/lib/model-resolution";
import { orgConnectorHref } from "@/lib/connector-link";
import { toolsLabel } from "@/lib/mcp-tools";
import { networkMode, networkSummary } from "@/lib/network";
import { api } from "@/lib/api";
import {
  canEdit,
  currentVersion,
  previousVersion,
  productionVersion,
  sortedVersions,
  versionOf,
} from "@/lib/agent-versions";
import { relative, usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { describe, effectiveBindings, writesTo } from "@/lib/memories";
import type { Agent, AgentSpec, AgentVersion } from "@/lib/types";
import { workspaceLine } from "@/lib/workspace";
import { languageLabel, languageLine } from "@/lib/language";
import { skillHref } from "@/lib/skill-slug";
import { AgentDetailsCard } from "./details";
import { RestoreDialog } from "./history";
import { RuntimeRow } from "./runtime-row";
import { inheritsMemory, sectionSummaries, toolSources } from "./spec-summary";

/**
 * One version of an agent, read-only and grouped (S40-12, ADR 0076). People read an agent far more often
 * than they edit it, so the Definition tab opens on this and editing is a deliberate mode. Every field
 * of the spec is shown, in a group that says its value in one line even when it is folded; a field this
 * console does not know is shown as JSON rather than dropped.
 */

/** Lines of instructions shown before "Show all". */
export const INSTRUCTION_LINES = 12;

const KNOWN_FIELDS = new Set([
  "instructions",
  "model",
  "backend",
  "runtime",
  "limits",
  "budget",
  "skills",
  "mcp_servers",
  "knowledge",
  "memory",
  "memories",
  "evals",
  "network",
  "workspace",
  "tools",
  "language",
]);

const here = (slug: string, query: string) => `/agents/${slug}?${query}`;

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </>
  );
}

/** A code agent names an image; whether the operator pinned it by digest is the platform's to say (ADR 0063). */
export function CodeRuntimeRow({
  runtime,
}: {
  runtime: { image: string; command?: string[] };
}) {
  const { t } = useMessages();
  const images = useQuery({
    queryKey: ["platform-agent-images"],
    queryFn: () => api.agentImages(),
    retry: false,
  });
  const pinned = images.data?.find(
    (i) => i.name === runtime.image,
  )?.digest_pinned;
  return (
    <span data-testid="runtime-code">
      <span className="rounded border border-line px-1.5 py-0.5">
        Code · {runtime.image}
      </span>{" "}
      <span
        className={pinned === false ? "text-warn" : "text-ink-muted"}
        data-testid="image-pinned"
      >
        {pinned === undefined
          ? ""
          : pinned
            ? t("agents.definition.pinnedDigest")
            : t("agents.definition.notPinnedDigest")}
      </span>
      <span className="mt-1 block font-mono text-ink-muted">
        {(runtime.command ?? []).join(" ")}
      </span>
    </span>
  );
}

/** The memories a run of this version binds, in precedence order, and where it writes (S40-11, ADR 0075). */
function MemoryList({ spec }: { spec: AgentSpec }) {
  const { t } = useMessages();
  const bindings = effectiveBindings(spec);
  if (inheritsMemory(spec))
    return <span data-testid="memory-bindings">{t("agents.inherited")}</span>;
  if (bindings.length === 0)
    return (
      <span data-testid="memory-bindings">
        {t("agents.definition.noMemory")}
      </span>
    );
  return (
    <div data-testid="memory-bindings">
      <ol className="list-decimal pl-5">
        {bindings.map((b) => (
          <li key={`${b.scope}:${b.slug}`}>
            {describe(b)}{" "}
            <span className="text-ink-muted">
              {"\u2014"}{" "}
              {b.mode === "write"
                ? t("agents.definition.readWritten")
                : t("agents.definition.readOnly")}
            </span>
          </li>
        ))}
      </ol>
      <p className="mt-1 text-xs text-ink-muted">It {writesTo(bindings)}.</p>
    </div>
  );
}

function InstructionsText({ text }: { text: string }) {
  const { t } = useMessages();
  const [all, setAll] = useState(false);
  if (!text)
    return (
      <p className="text-xs text-ink-muted">
        {t("agents.definition.noInstructions")}
      </p>
    );
  const lines = text.split("\n");
  const long = lines.length > INSTRUCTION_LINES;
  return (
    <div className="space-y-2">
      <pre
        aria-label={t("agents.definition.instructions")}
        className="whitespace-pre-wrap break-words rounded bg-surface-muted p-3 text-xs"
      >
        {long && !all ? lines.slice(0, INSTRUCTION_LINES).join("\n") : text}
      </pre>
      {long && (
        <button
          type="button"
          className="text-xs underline"
          aria-expanded={all}
          onClick={() => setAll(!all)}
        >
          {all
            ? t("agents.definition.fewerLines")
            : t("agents.definition.allLines", { count: lines.length })}
        </button>
      )}
    </div>
  );
}

/** Which revisions projects pin, and the bar's other facts. */
function pins(agent: Agent): Array<{ project: string; version: number }> {
  return sortedVersions(agent).flatMap((v) =>
    (v.pinned_by ?? []).map((project) => ({ project, version: v.version })),
  );
}

function VersionBar({ agent, shown }: { agent: Agent; shown: AgentVersion }) {
  const { t } = useMessages();
  const router = useRouter();
  const current = currentVersion(agent);
  const production = productionVersion(agent);
  const may = canEdit(agent);
  const before = previousVersion(agent, shown.version);
  const pinned = pins(agent);
  const suffix = shown.version === current ? "" : `&version=${shown.version}`;
  return (
    <Card data-testid="version-bar">
      <div className="space-y-3">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="font-mono text-lg font-semibold">
            v{shown.version}
          </span>
          {shown.version === current ? (
            <Badge tone="ok">{t("agents.history.current")}</Badge>
          ) : (
            <Badge tone="neutral">{t("agents.definition.older")}</Badge>
          )}
          {shown.restored_from != null && (
            <Badge tone="accent">
              {t("agents.history.restoredFrom", {
                version: shown.restored_from,
              })}
            </Badge>
          )}
          <span className="text-xs text-ink-muted">
            {shown.created_by
              ? t("agents.definition.publishedBy", { who: shown.created_by })
              : t("agents.definition.published")}
            {shown.created_at ? ` ${relative(shown.created_at)}` : ""}
          </span>
        </div>
        <p className="text-sm" data-testid="version-message">
          {shown.message ? (
            `“${shown.message}”`
          ) : (
            <span className="text-ink-muted">
              {t("agents.history.noMessage")}
            </span>
          )}
        </p>
        {shown.version === current && (
          <p className="text-xs text-ink-muted" data-testid="current-note">
            {production === current
              ? t("agents.definition.currentNote")
              : t("agents.definition.currentNoteProduction", {
                  version: production ?? "",
                })}
          </p>
        )}
        {pinned.length > 0 && (
          <p className="text-xs text-ink-muted" data-testid="pinned">
            {t("agents.history.pinnedBy", {
              projects: pinned
                .map((p) => `${p.project} (v${p.version})`)
                .join(", "),
            })}
          </p>
        )}
        <div className="flex flex-wrap items-end gap-3">
          <Field label={t("agents.definition.version")}>
            {(props) => (
              <Select
                {...props}
                value={shown.version}
                onChange={(e) => {
                  const n = Number(e.target.value);
                  router.push(
                    n === current
                      ? here(agent.slug, "tab=definition")
                      : here(agent.slug, `tab=definition&version=${n}`),
                  );
                }}
              >
                {sortedVersions(agent).map((v) => (
                  <option key={v.version} value={v.version}>
                    {`v${v.version}${v.version === current ? ` — ${t("agents.history.current")}` : ""}${v.message ? ` — “${v.message.length > 40 ? `${v.message.slice(0, 39)}…` : v.message}”` : ""}`}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          {may ? (
            <Link
              href={here(agent.slug, `tab=definition&edit=1${suffix}`)}
              className={buttonClasses("primary", "md")}
            >
              {t("agents.definition.edit")}
            </Link>
          ) : (
            <Button disabled aria-describedby="why-readonly">
              {t("agents.definition.edit")}
            </Button>
          )}
          {before && (
            <Link
              href={here(
                agent.slug,
                `tab=history&compare=${before.version}..${shown.version}`,
              )}
              className={buttonClasses("secondary", "md")}
            >
              {t("agents.definition.compareWith", { version: before.version })}
            </Link>
          )}
        </div>
        {!may && (
          <p
            id="why-readonly"
            className="text-sm text-ink-muted"
            data-testid="why-readonly"
          >
            {agent.cannot_reason ?? t("agents.common.mayNotChange")}
          </p>
        )}
      </div>
    </Card>
  );
}

/** The section of a project's settings page that sets what an agent leaves to its project. */
export type ProjectSettingsSection = "agents-models" | "network" | "tools";

/**
 * A value the agent leaves to the project that runs it, as a link to where it is set (owner review
 * of 2026-11-03: "The project's profile" was a dead end). A project agent has one project, so the link
 * goes to that section of its settings; an organisation agent runs in any project, so it says so and
 * points at the projects, plus the organisation-wide page that bounds the value when there is one.
 */
export function ProjectSetting({
  agent,
  section,
  children,
  organisation,
}: {
  agent: Pick<Agent, "scope" | "project"> | undefined;
  section: ProjectSettingsSection;
  children: ReactNode;
  organisation?: { href: string; label: string };
}) {
  const { t } = useMessages();
  const project = agent?.scope === "project" ? agent.project : null;
  const also = organisation && (
    <>
      {" "}
      <span className="text-ink-muted">
        {"\u00b7"}{" "}
        <Link href={organisation.href} className="underline">
          {organisation.label}
        </Link>
      </span>
    </>
  );
  if (project) {
    return (
      <span data-testid={`inherited-${section}`}>
        <Link href={`/p/${project}/settings#${section}`} className="underline">
          {children}
        </Link>
        <span className="text-ink-muted"> ({project})</span>
        {also}
      </span>
    );
  }
  return (
    <span data-testid={`inherited-${section}`}>
      {children}{" "}
      <span className="text-ink-muted">
        {"\u2014"} {t("agents.definition.setIn")}{" "}
        <Link href="/projects" className="underline">
          {t("agents.definition.eachProject")}
        </Link>
      </span>
      {also}
    </span>
  );
}

/**
 * The model a version names, the way the agent's page says a model (OR-1204-03): the provider's mark and
 * model, the alias it is reached by, and the name the version writes, small, beside it.
 */
function DefinedModel({ org, model }: { org: string; model: string }) {
  const catalogue = useQuery({
    queryKey: ["model-catalogue", org],
    queryFn: () => api.modelCatalogue(org),
    retry: false,
  });
  const rows = groupBySize(resolveModel(model, catalogue.data)).filter(
    ({ row }) => row.known,
  );
  return (
    <span className="space-y-1" data-testid="definition-model">
      {rows.map(({ row, sizes }) => (
        <span key={row.modelName} className="flex flex-wrap items-center gap-x-2">
          {sizes.length > 0 && (
            <span className="text-xs text-ink-muted">{sizes.join(", ")}</span>
          )}
          <ModelLabel row={row} />
        </span>
      ))}
      <span className="block font-mono text-xs text-ink-muted">{model}</span>
    </span>
  );
}

/** The MCP connectors an agent version may call, each a link to its card (owner review of 2026-10-28). */
export function AgentMcpServers({
  servers,
  agent,
}: {
  servers: NonNullable<AgentSpec["mcp_servers"]>;
  agent?: Pick<Agent, "scope" | "project">;
}) {
  const { t } = useMessages();
  if (servers.length === 0)
    return (
      <ProjectSetting
        agent={agent}
        section="tools"
        organisation={{
          href: "/connectors/mcp-servers",
          label: t("agents.composition.mcpServers"),
        }}
      >
        {t("agents.definition.platformServers")}
      </ProjectSetting>
    );
  return (
    <ul>
      {servers.map((s) => (
        <li key={s.connector ?? s.profile}>
          {s.connector === undefined ? (
            <span className="font-mono">{s.profile}</span>
          ) : (
            <Link
              href={orgConnectorHref(s.connector)}
              className="font-mono underline"
            >
              {s.connector}
            </Link>
          )}
          <span className="text-ink-muted">
            {" "}
            {"—"} {toolsLabel(s.tools)}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function DefinitionView({
  org,
  agent,
  version,
}: {
  org: string;
  agent: Agent;
  version: number | null;
}) {
  const { t } = useMessages();
  const current = currentVersion(agent);
  const shown =
    (version != null ? versionOf(agent, version) : undefined) ??
    versionOf(agent, current) ??
    sortedVersions(agent)[0];
  const [restoring, setRestoring] = useState(false);
  if (!shown)
    return (
      <p className="text-sm text-ink-muted">{t("agents.history.noVersion")}</p>
    );
  const spec: AgentSpec = shown.spec;
  const normal = normalizeSpec(spec);
  const summaries = sectionSummaries(spec, t);
  const unknown = Object.entries(normal).filter(
    ([key]) => !KNOWN_FIELDS.has(key),
  );
  const lines =
    (spec.instructions ?? "") === ""
      ? 0
      : (spec.instructions ?? "").split("\n").length;
  const older = shown.version !== current;
  const may = canEdit(agent);
  return (
    <div className="space-y-4">
      <VersionBar agent={agent} shown={shown} />
      {older && (
        <Alert
          tone="warn"
          title={t("agents.definition.reading", { version: shown.version })}
        >
          <p className="text-sm">
            {t("agents.definition.isCurrent", { version: current })}{" "}
            <Link
              href={here(
                agent.slug,
                `tab=history&compare=${shown.version}..${current}`,
              )}
              className="underline"
            >
              {t("agents.definition.compareWith", { version: current })}
            </Link>
          </p>
          <div className="mt-2">
            <Button
              size="sm"
              disabled={!may}
              onClick={() => setRestoring(true)}
            >
              {t("agents.history.restoreAsNext", {
                next: agent.latest_version + 1,
              })}
            </Button>
          </div>
        </Alert>
      )}
      {restoring && (
        <RestoreDialog
          org={org}
          agent={agent}
          version={shown.version}
          open
          onClose={() => setRestoring(false)}
        />
      )}

      <div className="space-y-3" data-testid="definition-groups">
        <Disclosure
          title={t("agents.definition.about")}
          summary={`${agent.display_name}${(agent.tags ?? []).length ? ` · ${(agent.tags ?? []).join(", ")}` : ""}`}
        >
          <AgentDetailsCard bare org={org} agent={agent} />
        </Disclosure>

        <Disclosure
          title={t("agents.definition.instructions")}
          summary={`${lines ? (lines === 1 ? t("agents.definition.linesOne") : t("agents.definition.linesMany", { count: lines })) : t("agents.summary.none")}${spec.language ? t("agents.definition.outputIn", { language: languageLabel(spec.language) }) : ""}`}
          defaultOpen
        >
          <InstructionsText text={spec.instructions ?? ""} />
          <p className="mt-2 text-xs text-ink-muted">
            {t("agents.definition.outputLanguage")}{" "}
            <span data-testid="agent-language-line">{languageLine(spec)}</span>
          </p>
        </Disclosure>

        <Disclosure
          title={t("agents.definition.modelRuntime")}
          summary={t("agents.definition.modelSummary", {
            model: summaries.model,
            workspace: summaries.workspace,
          })}
        >
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
            <Row label={t("agents.builtin.model")}>
              {spec.model ? (
                <DefinedModel org={org} model={spec.model} />
              ) : (
                <ProjectSetting
                  agent={agent}
                  section="agents-models"
                  organisation={{
                    href: "/admin/models",
                    label: t("agents.definition.orgTiers"),
                  }}
                >
                  {t("agents.inherited")}
                </ProjectSetting>
              )}
            </Row>
            <Row label={t("agents.builder.effort")}>
              <span data-testid="agent-effort-line">
                <EffortGauge
                  effort={effortOf(spec.effort) ?? "auto"}
                  testId="definition-effort"
                />
                <span className="block text-xs text-ink-muted">
                  {spec.effort
                    ? t("agents.effort.setInVersion")
                    : t("agents.effort.unset")}
                </span>
              </span>
            </Row>
            {spec.runtime?.kind === "code" ? (
              <Row label={t("agents.definition.runtime")}>
                <CodeRuntimeRow runtime={spec.runtime} />
              </Row>
            ) : spec.runtime?.kind === "prompt" ||
              spec.runtime?.kind === "voice" ||
              spec.runtime?.kind === "hosted" ? (
              <Row label={t("agents.definition.runtime")}>
                <RuntimeRow runtime={spec.runtime} />
              </Row>
            ) : (
              <Row label={t("agents.definition.backend")}>
                {spec.backend ?? (
                  <ProjectSetting agent={agent} section="agents-models">
                    {t("agents.definition.theProjects")}
                  </ProjectSetting>
                )}
              </Row>
            )}
            <Row label={t("agents.definition.workspace")}>
              <span data-testid="agent-workspace-line">
                {workspaceLine(spec)}
              </span>
              <span
                className="block text-xs text-ink-muted"
                data-testid="agent-repository-source"
              >
                {t("agents.definition.repository")}
              </span>
            </Row>
          </dl>
        </Disclosure>

        <Disclosure
          title={t("agents.mcpClients.tools")}
          summary={summaries.tools}
        >
          <dl
            className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5"
            data-testid="tool-sources"
          >
            {toolSources(spec, t).map((source) => (
              <Row key={source.id} label={source.label}>
                <span data-testid={`tool-source-${source.id}`}>
                  {source.named === null ? (
                    <ProjectSetting agent={agent} section="tools">
                      {t("agents.inherited")}
                    </ProjectSetting>
                  ) : source.named.length === 0 ? (
                    t("agents.definition.closed")
                  ) : (
                    <span className="font-mono">{source.named.join(", ")}</span>
                  )}
                </span>
              </Row>
            ))}
            <Row label={t("agents.composition.mcpServers")}>
              <AgentMcpServers servers={spec.mcp_servers ?? []} agent={agent} />
            </Row>
          </dl>
        </Disclosure>

        <Disclosure
          title={t("agents.definition.knowledgeSkills")}
          summary={t("agents.definition.knowledgeSummary", {
            skills: summaries.skills,
            knowledge: summaries.knowledge,
          })}
        >
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
            <Row label={t("agents.composition.skills")}>
              {(spec.skills ?? []).length === 0
                ? t("agents.definition.none")
                : (spec.skills ?? []).map((s) => (
                    <Link
                      key={s.slug}
                      href={skillHref(s.slug)}
                      className="mr-2 underline"
                    >
                      {s.slug}
                      {s.version ? `@${s.version}` : ""}
                    </Link>
                  ))}
            </Row>
            <Row label={t("agents.access.knowledge")}>
              {(spec.knowledge ?? []).length === 0
                ? t("agents.definition.none")
                : (spec.knowledge ?? []).map((k) => k.slug).join(", ")}
            </Row>
          </dl>
        </Disclosure>

        <Disclosure
          title={t("agents.builtin.memory")}
          summary={summaries.memory}
        >
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
            <Row label={t("agents.builtin.memory")}>
              <MemoryList spec={spec} />
            </Row>
          </dl>
        </Disclosure>

        <Disclosure
          title={t("agents.definition.networkAccess")}
          summary={summaries.network}
        >
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
            <Row label={t("agents.definition.network")}>
              <span data-testid="agent-network-line">
                {networkMode(spec.network) === "project" ? (
                  <ProjectSetting agent={agent} section="network">
                    {networkSummary(spec.network)}
                  </ProjectSetting>
                ) : (
                  networkSummary(spec.network)
                )}
              </span>
            </Row>
          </dl>
        </Disclosure>

        <Disclosure
          title={t("agents.composition.limits")}
          summary={summaries.limits}
        >
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
            <Row label={t("agents.definition.maxTurns")}>
              {spec.limits?.max_turns ?? t("agents.definition.roleDefault")}
            </Row>
            <Row label={t("agents.definition.maxMinutes")}>
              {spec.limits?.max_minutes ?? t("agents.definition.roleDefault")}
            </Row>
            <Row label={t("agents.definition.perRun")}>
              {spec.budget?.run_usd != null
                ? usd(spec.budget.run_usd)
                : t("agents.definition.noCap")}
            </Row>
            <Row label={t("agents.definition.perDay")}>
              {spec.budget?.daily_usd != null
                ? usd(spec.budget.daily_usd)
                : t("agents.definition.noCap")}
            </Row>
            <Row label={t("agents.definition.perMonth")}>
              {spec.budget?.monthly_usd != null
                ? usd(spec.budget.monthly_usd)
                : t("agents.definition.noCap")}
            </Row>
          </dl>
        </Disclosure>

        <Disclosure
          title={t("agents.definition.evalSuite")}
          summary={summaries.evals}
        >
          {(spec.evals ?? []).length === 0 ? (
            <p className="text-sm text-ink-muted">
              {t("agents.definition.noCase")}
            </p>
          ) : (
            <ul className="space-y-1 text-sm">
              {(spec.evals ?? []).map((c) => (
                <li key={c.name}>
                  <span className="font-medium">{c.name}</span>
                  <span className="text-xs text-ink-muted">
                    {" "}
                    {"—"}{" "}
                    {t("agents.definition.caseCounts", {
                      must: (c.must_contain ?? []).length,
                      mustNot: (c.must_not_contain ?? []).length,
                    })}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Disclosure>

        {unknown.length > 0 && (
          <Disclosure
            title={t("agents.definition.otherFields")}
            summary={unknown.map(([key]) => key).join(", ")}
          >
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
              {unknown.map(([key, value]) => (
                <Row key={key} label={key}>
                  <code className="break-all text-xs">
                    {JSON.stringify(value)}
                  </code>
                </Row>
              ))}
            </dl>
          </Disclosure>
        )}
      </div>
    </div>
  );
}

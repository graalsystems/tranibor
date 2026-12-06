// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import {
  BookOpen,
  Brain,
  Cpu,
  Gauge,
  Library,
  ShieldCheck,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { useDocsUrl } from "@/components/docs-link";
import { ModelLabel } from "@/components/model-label";
import { EffortGauge } from "@/components/effort-gauge";
import { Badge, Card, IconTile } from "@/components/ui";
import { canEdit, currentVersion, versionOf } from "@/lib/agent-versions";
import { effortOf } from "@/lib/effort";
import { api } from "@/lib/api";
import { usd } from "@/lib/format";
import { harnessOf } from "@/lib/harness";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { describe, effectiveBindings, IMPLICIT } from "@/lib/memories";
import {
  groupBySize,
  resolveModel,
  type ResolvedModel,
} from "@/lib/model-resolution";
import { sourceFile } from "@/lib/publishing";
import { skillHref } from "@/lib/skill-slug";
import type {
  Agent,
  AgentSpec,
  KnowledgeBase,
  MemoryStore,
  ModelCatalogue,
  Skill,
} from "@/lib/types";
import { GROUP_HUES } from "@/components/shell/navigation";
import type { Translate } from "./registry";
import { inheritsMemory, missingComponents, toolSources } from "./spec-summary";
import { orgConnectorHref } from "@/lib/connector-link";
import { CONTENT_NAME, ownGuardrails, writesNone } from "./own-guardrails";

/**
 * The components of the current version in one card on the Overview tab (S60-07, ADR 0127; redone after the
 * product owner's review of 2026-11-12): an agent is read first here, so a flat list of slugs and a
 * "none (closed)" that looked like "uses nothing" made a working agent look empty.
 *
 * It reads the version's spec, and four lists the console already caches (model catalogue, knowledge bases,
 * skills, memories) to say what each reference IS: the model a request resolves to for this organisation,
 * a knowledge base's size, a skill's description. A list that fails to load leaves the bare reference, a
 * fact the catalogue does not hold is left out, never guessed.
 */

const LABEL: Record<string, MessageKey> = {
  model: "agents.access.component.model",
  "tools.catalogue": "agents.composition.missing.catalogue",
  "tools.extensions": "agents.composition.missing.extensions",
  "tools.web": "agents.composition.missing.web",
  memories: "agents.access.component.memory",
};

/** The sidebar's icons (`shell/navigation.tsx`): knowledge Library, skills BookOpen, memories Brain. */
const HUE = GROUP_HUES.define;

function Section({
  icon,
  title,
  testid,
  children,
  aside,
}: {
  icon: LucideIcon;
  title: string;
  testid: string;
  children: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <section
      className="space-y-2"
      aria-labelledby={`${testid}-title`}
      data-testid={testid}
    >
      <div className="flex items-center gap-2">
        <IconTile icon={icon} hue={HUE} />
        <h3 id={`${testid}-title`} className="text-sm font-semibold">
          {title}
        </h3>
        {aside}
      </div>
      <div className="space-y-1.5 pl-8 text-sm">{children}</div>
    </section>
  );
}

const Muted = ({
  children,
  testid,
}: {
  children: ReactNode;
  testid?: string;
}) => (
  <p className="text-ink-muted" data-testid={testid}>
    {children}
  </p>
);

/** `n` things, from a key for one and a key for many (`{count}`). */
const plural = (t: Translate, n: number, one: MessageKey, many: MessageKey) =>
  n === 1 ? t(one) : t(many, { count: n });

function ModelRow({
  sizes,
  scaled,
  row,
}: {
  sizes: string[];
  scaled: Array<{ size: string; factor: number }>;
  row: ResolvedModel;
}) {
  const { t } = useMessages();
  return (
    <li
      className="flex flex-wrap items-center gap-x-2 gap-y-1"
      data-testid={`composition-model-${row.modelName}`}
    >
      {sizes.length > 0 && (
        <span className="w-14 shrink-0 text-xs text-ink-muted">
          {t("agents.composition.size", { sizes: sizes.join(", ") })}
        </span>
      )}
      <ModelLabel row={row} />
      {row.reasoning === true && (
        <Badge tone="info">{t("agents.composition.reasoning")}</Badge>
      )}
      {row.reasoning === false && (
        <Badge tone="neutral">{t("agents.composition.noReasoning")}</Badge>
      )}
      {scaled.map((x) => (
        <span key={x.size} className="text-xs text-ink-muted">
          {t("agents.composition.turnLimit", {
            size: x.size,
            factor: x.factor,
          })}
        </span>
      ))}
    </li>
  );
}

/**
 * The version's reasoning effort (ADR 0255), where it is set and who may ask for another (OR-1204-02, owner
 * review of 2026-12-04: "I still don't see the effort"). Unset is `auto`: the provider decides.
 */
export function EffortLine({
  spec,
  agent,
  reasoning,
}: {
  spec: AgentSpec;
  agent: Agent;
  /** `false` when the catalogue says every model the request resolves to does not reason. */
  reasoning: boolean | null;
}) {
  const { t } = useMessages();
  const set = effortOf(spec.effort);
  const effort = set ?? "auto";
  const may = canEdit(agent);
  const base = `/agents/${encodeURIComponent(agent.slug)}?tab=definition`;
  return (
    <p
      className="flex flex-wrap items-center gap-x-2 gap-y-1"
      data-testid="composition-effort"
    >
      <span className="text-xs text-ink-muted">
        {t("agents.builder.effort")}
      </span>
      <EffortGauge effort={effort} testId="composition-effort-gauge" />
      <span className="text-xs text-ink-muted">
        {set ? t("agents.effort.setInVersion") : t("agents.effort.unset")}
      </span>
      <Link
        href={may ? `${base}&edit=1` : base}
        className="text-xs underline"
        data-testid="composition-effort-link"
      >
        {may ? t("agents.effort.change") : t("agents.effort.where")}
      </Link>
      {set && set !== "auto" && reasoning === false && (
        <Badge tone="warn" data-testid="composition-effort-ignored">
          {t("agents.effort.ignored")}
        </Badge>
      )}
    </p>
  );
}

function ModelSection({
  spec,
  agent,
  catalogue,
}: {
  spec: AgentSpec;
  agent: Agent;
  catalogue: ModelCatalogue | undefined;
}) {
  const { t } = useMessages();
  const requested = spec.model?.trim();
  const groups = groupBySize(resolveModel(requested, catalogue));
  const harness = harnessOf(spec);
  const reasoning =
    groups.length > 0 && groups.every(({ row }) => row.reasoning === false)
      ? false
      : null;
  return (
    <Section
      icon={Cpu}
      title={t("agents.builtin.model")}
      testid="composition-model"
    >
      {requested ? (
        <>
          <p>
            <span className="text-xs text-ink-muted">
              {t("agents.composition.requested")}
            </span>
            <span className="font-mono">{requested}</span>
            {requested === "profile:by_size" && (
              <span className="text-xs text-ink-muted">
                {t("agents.composition.bySize")}
              </span>
            )}
          </p>
          {catalogue ? (
            <ul
              className="space-y-1.5"
              data-testid="composition-model-resolved"
            >
              {groups.map(({ row, sizes, scaled }) => (
                <ModelRow
                  key={row.modelName}
                  row={row}
                  sizes={sizes}
                  scaled={scaled}
                />
              ))}
            </ul>
          ) : (
            <Muted>{t("agents.composition.notLoaded")}</Muted>
          )}
        </>
      ) : (
        <p>{t("agents.inherited")}</p>
      )}
      <EffortLine spec={spec} agent={agent} reasoning={reasoning} />
      {harness.kind === "coding" && (
        <p className="text-xs text-ink-muted" data-testid="composition-harness">
          {harness.backend
            ? t("agents.composition.carriedBy", { backend: harness.backend })
            : t("agents.composition.carriedByProject")}
        </p>
      )}
    </Section>
  );
}

function ToolLink({
  href,
  children,
  external,
  testid,
}: {
  href: string;
  children: ReactNode;
  external?: boolean;
  testid: string;
}) {
  return external ? (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="font-mono underline"
      data-testid={testid}
    >
      {children}
    </a>
  ) : (
    <Link href={href} className="font-mono underline" data-testid={testid}>
      {children}
    </Link>
  );
}

function Origin({
  title,
  testid,
  children,
}: {
  title: string;
  testid: string;
  children: ReactNode;
}) {
  return (
    <div data-testid={testid}>
      <p className="text-xs font-medium text-ink-muted">{title}</p>
      <div className="mt-0.5">{children}</div>
    </div>
  );
}

function ToolsSection({ spec }: { spec: AgentSpec }) {
  const { t } = useMessages();
  const docsTools = useDocsUrl("build/tools");
  const harness = harnessOf(spec);
  const sources = toolSources(spec, t);
  const servers = (spec.mcp_servers ?? []).filter((s) => s.connector);
  const none = (
    <span className="text-ink-muted">
      {t("agents.composition.noneDeclared")}
    </span>
  );
  const named = (id: "catalogue" | "extensions" | "web") =>
    sources.find((s) => s.id === id)!.named;
  const list = (
    id: "catalogue" | "extensions" | "web",
    item: (name: string) => ReactNode,
  ) => {
    const names = named(id);
    if (names === null)
      return <span className="text-ink-muted">{t("agents.inherited")}</span>;
    if (names.length === 0) return none;
    return (
      <span className="flex flex-wrap gap-x-3 gap-y-0.5">
        {names.map((name) => (
          <span key={name}>{item(name)}</span>
        ))}
      </span>
    );
  };
  return (
    <Section
      icon={Wrench}
      title={t("agents.mcpClients.tools")}
      testid="composition-tools"
    >
      <p
        className="text-xs text-ink-muted"
        data-testid="composition-tools-legend"
      >
        {t("agents.composition.toolsLegend")}
      </p>
      <Origin
        title={t("agents.composition.builtIn")}
        testid="composition-tools-builtin"
      >
        {harness.kind === "none" ? (
          <Muted testid="composition-builtin-none">
            {t("agents.composition.noneReason", {
              reason: harness.reason ?? "",
            })}
          </Muted>
        ) : (
          <>
            <ul className="space-y-0.5" data-testid="composition-builtin-tools">
              {harness.tools.map((tool) => (
                <li
                  key={tool.id}
                  data-testid={`composition-builtin-${tool.id}`}
                >
                  <span className="font-medium">{tool.label}</span>{" "}
                  <span className="text-ink-muted">{tool.detail}</span>
                  {tool.id === "shell" && (
                    <>
                      {" "}
                      <a
                        className="underline"
                        href={sourceFile(
                          "docs/security.md#what-a-coding-agent-can-run",
                        )}
                        target="_blank"
                        rel="noreferrer"
                        data-testid="composition-shell-limits"
                      >
                        {t("agents.composition.enforced")}
                      </a>
                    </>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
      </Origin>
      <Origin
        title={t("agents.composition.platformTools")}
        testid="composition-tools-platform"
      >
        <ul className="space-y-0.5">
          <li data-testid="composition-tools-catalogue">
            <span className="text-ink-muted">
              {t("agents.toolSource.catalogue")}{" "}
            </span>
            {list("catalogue", (name) => (
              <ToolLink
                href={docsTools}
                external
                testid={`composition-tool-catalogue-${name}`}
              >
                {name}
              </ToolLink>
            ))}
          </li>
          <li data-testid="composition-tools-extensions">
            <span className="text-ink-muted">
              {t("agents.toolSource.extensions")}{" "}
            </span>
            {list("extensions", (name) => (
              <ToolLink
                href="/library/plugins"
                testid={`composition-tool-extension-${name}`}
              >
                {name}
              </ToolLink>
            ))}
          </li>
          <li data-testid="composition-tools-web">
            <span className="text-ink-muted">
              {t("agents.toolSource.web")}{" "}
            </span>
            {list("web", (name) => (
              <span className="font-mono">
                {name === "fetch"
                  ? t("agents.composition.webFetch")
                  : t("agents.composition.webSearch")}
              </span>
            ))}
          </li>
        </ul>
      </Origin>
      <Origin
        title={t("agents.composition.mcpServers")}
        testid="composition-tools-mcp"
      >
        {servers.length === 0 ? (
          none
        ) : (
          <ul className="space-y-0.5">
            {servers.map((server) => (
              <li key={server.connector ?? server.profile}>
                {server.connector === undefined ? (
                  <span className="font-mono">{server.profile}</span>
                ) : (
                  <ToolLink
                    href={orgConnectorHref(server.connector)}
                    testid={`composition-mcp-${server.connector}`}
                  >
                    {server.connector}
                  </ToolLink>
                )}
                {(server.tools ?? []).length > 0 && (
                  <span className="text-xs text-ink-muted">
                    {plural(
                      t,
                      server.tools!.length,
                      "agents.composition.grantedOne",
                      "agents.composition.grantedMany",
                    )}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </Origin>
    </Section>
  );
}

function KnowledgeSection({
  spec,
  bases,
}: {
  spec: AgentSpec;
  bases: KnowledgeBase[] | undefined;
}) {
  const { t } = useMessages();
  const used = spec.knowledge ?? [];
  return (
    <Section
      icon={Library}
      title={t("agents.access.knowledge")}
      testid="composition-knowledge"
    >
      {used.length === 0 ? (
        <Muted>{t("agents.composition.noBase")}</Muted>
      ) : (
        <ul className="space-y-1">
          {used.map((k) => {
            const base = bases?.find((b) => b.slug === k.slug);
            return (
              <li key={k.slug} data-testid={`composition-kb-${k.slug}`}>
                <Link
                  href={`/knowledge/${k.slug}`}
                  className="font-medium underline"
                >
                  {base?.name ?? k.slug}
                </Link>
                {base && (
                  <span className="text-xs text-ink-muted">{` · ${plural(t, base.document_count ?? 0, "agents.composition.documentsOne", "agents.composition.documentsMany")} · ${base.serving_mode === "index" ? t("agents.composition.byIndex") : t("agents.composition.inWorkspace")}`}</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}

function SkillsSection({
  spec,
  skills,
}: {
  spec: AgentSpec;
  skills: Skill[] | undefined;
}) {
  const { t } = useMessages();
  const used = spec.skills ?? [];
  return (
    <Section
      icon={BookOpen}
      title={t("agents.composition.skills")}
      testid="composition-skills"
    >
      {used.length === 0 ? (
        <Muted>{t("agents.composition.noSkill")}</Muted>
      ) : (
        <ul className="space-y-1">
          {used.map((s) => {
            const skill = skills?.find((x) => x.slug === s.slug);
            return (
              <li key={s.slug} data-testid={`composition-skill-${s.slug}`}>
                <Link
                  href={skillHref(s.slug)}
                  className="font-medium underline"
                >
                  {s.slug}
                </Link>
                <span className="text-xs text-ink-muted">
                  {s.version ? ` @${s.version}` : ""}
                </span>
                {skill?.description && (
                  <span className="block text-xs text-ink-muted">
                    {skill.description}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}

function MemorySection({
  spec,
  stores,
}: {
  spec: AgentSpec;
  stores: MemoryStore[] | undefined;
}) {
  const { t } = useMessages();
  const bindings = effectiveBindings(spec);
  return (
    <Section
      icon={Brain}
      title={t("agents.builtin.memory")}
      testid="composition-memory"
      aside={
        bindings.length > 0 ? (
          <a
            href="#agent-memory"
            className="text-xs underline"
            data-testid="composition-memory-search"
          >
            {t("agents.memorySearch.link")}
          </a>
        ) : undefined
      }
    >
      {inheritsMemory(spec) ? (
        <p>{t("agents.inherited")}</p>
      ) : bindings.length === 0 ? (
        <Muted>{t("agents.composition.noMemory")}</Muted>
      ) : (
        <ul className="space-y-1">
          {bindings.map((b) => {
            const name = describe(b, stores);
            const implicit = b.scope === "project" && b.slug in IMPLICIT;
            const detail = `${b.scope === "global" ? t("agents.composition.organisation") : t("agents.composition.project")} · ${b.mode === "write" ? t("agents.composition.readsWrites") : t("agents.composition.reads")}`;
            return (
              <li
                key={`${b.scope}:${b.slug}`}
                data-testid={`composition-memory-${b.scope}-${b.slug}`}
              >
                {b.scope === "global" ? (
                  <Link
                    href={`/memories/${b.slug}`}
                    className="font-medium underline"
                  >
                    {name}
                  </Link>
                ) : (
                  <span className="font-medium">{name}</span>
                )}
                <span className="text-xs text-ink-muted">{` · ${detail}${implicit ? t("agents.composition.everyProject") : ""}`}</span>
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}

function LimitsSection({ spec }: { spec: AgentSpec }) {
  const { t } = useMessages();
  const parts: Array<[string, string]> = [];
  if (spec.limits?.max_turns != null)
    parts.push([
      t("agents.composition.turns"),
      t("agents.summary.aRun", { usd: spec.limits.max_turns }),
    ]);
  if (spec.limits?.max_minutes != null)
    parts.push([
      t("agents.composition.time"),
      t("agents.composition.minARun", { minutes: spec.limits.max_minutes }),
    ]);
  if (spec.budget?.run_usd != null)
    parts.push([
      t("agents.composition.budget"),
      t("agents.summary.aRun", { usd: usd(spec.budget.run_usd) }),
    ]);
  if (spec.budget?.daily_usd != null)
    parts.push([
      "",
      t("agents.summary.aDay", { usd: usd(spec.budget.daily_usd) }),
    ]);
  if (spec.budget?.monthly_usd != null)
    parts.push([
      "",
      t("agents.summary.aMonth", { usd: usd(spec.budget.monthly_usd) }),
    ]);
  return (
    <Section
      icon={Gauge}
      title={t("agents.composition.limits")}
      testid="composition-limits"
    >
      {parts.length === 0 ? (
        <Muted>{t("agents.composition.noLimits")}</Muted>
      ) : (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-0.5">
          {parts.map(([label, value]) => (
            <div key={value} className="contents">
              <dt className="text-xs text-ink-muted">{label}</dt>
              <dd className="font-mono">{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </Section>
  );
}

/** The version's own guardrails in a line each (owner review of 2026-12-05): they hold in every project, which
 * only adds to them; the Guardrails tab says them in full, and what a project adds. */
function GuardrailsSection({ spec, href }: { spec: AgentSpec; href: string }) {
  const { t } = useMessages();
  const own = ownGuardrails(spec);
  const count = (effect: "deny" | "ask" | "allow") =>
    own.rules.filter((r) => r.effect === effect).length;
  return (
    <Section
      icon={ShieldCheck}
      title={t("agents.guardrails.title")}
      testid="composition-guardrails"
    >
      {writesNone(own) ? (
        <Muted testid="composition-guardrails-none">
          {t("agents.composition.guardrailsNone")}
        </Muted>
      ) : (
        <ul className="space-y-0.5">
          {own.rules.length > 0 && (
            <li data-testid="composition-guardrails-rules">
              {t("agents.composition.guardrailsRules", {
                deny: count("deny"),
                ask: count("ask"),
                allow: count("allow"),
              })}
            </li>
          )}
          {own.fallback && (
            <li data-testid="composition-guardrails-default">
              {t(
                own.fallback === "deny"
                  ? "agents.composition.guardrailsDefaultDeny"
                  : "agents.composition.guardrailsDefaultAsk",
              )}
            </li>
          )}
          {own.content.length > 0 && (
            <li data-testid="composition-guardrails-content">
              {t("agents.composition.guardrailsContent", {
                checks: own.content
                  .map(
                    (c) =>
                      `${c.name in CONTENT_NAME ? t(CONTENT_NAME[c.name]!) : c.name}: ${c.value}`,
                  )
                  .join(" · "),
              })}
            </li>
          )}
          {own.hosts != null && (
            <li data-testid="composition-guardrails-network">
              {own.hosts.length === 0
                ? t("agents.guardrails.own.noInternet")
                : t("agents.guardrails.own.onlyHosts", {
                    hosts: own.hosts.join(", "),
                  })}
            </li>
          )}
        </ul>
      )}
      <Link
        href={href}
        className="underline"
        data-testid="composition-guardrails-link"
      >
        {t("agents.composition.guardrailsSee")}
      </Link>
    </Section>
  );
}

export function AgentComposition({
  org,
  agent,
}: {
  org: string;
  agent: Agent;
}) {
  const { t } = useMessages();
  const spec = versionOf(agent, currentVersion(agent))?.spec;
  // The lists below only sharpen the answer: the spec alone already says everything it declares.
  const catalogue = useQuery({
    queryKey: ["model-catalogue", org],
    queryFn: () => api.modelCatalogue(org),
    retry: false,
    enabled: Boolean(spec?.model),
  });
  const bases = useQuery({
    queryKey: ["knowledge", org],
    queryFn: () => api.knowledgeBases(org),
    retry: false,
    enabled: (spec?.knowledge ?? []).length > 0,
  });
  const skills = useQuery({
    queryKey: ["skills", org],
    queryFn: () => api.skills(org),
    retry: false,
    enabled: (spec?.skills ?? []).length > 0,
  });
  const stores = useQuery({
    queryKey: ["memories", org, "global"],
    queryFn: () => api.memories(org, { scope: "global" }),
    retry: false,
    enabled: (spec?.memories ?? []).some((b) => b.scope === "global"),
  });
  if (!spec) return null;
  const missing = missingComponents(spec);
  const base = `/agents/${agent.slug}`;
  return (
    <Card title="Composition" data-testid="agent-composition">
      <div className="space-y-5">
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <span>
            Version <span className="font-mono">v{currentVersion(agent)}</span>
          </span>
          {missing.length === 0 ? (
            <Badge tone="ok" data-testid="composition-complete">
              {t("agents.composition.complete")}
            </Badge>
          ) : (
            <Badge tone="warn" data-testid="composition-inherits">
              {t("agents.composition.inherits", {
                components: missing
                  .map((m) => (m in LABEL ? t(LABEL[m]!) : m))
                  .join(", "),
              })}
            </Badge>
          )}
        </p>
        <div className="grid gap-x-8 gap-y-5 lg:grid-cols-2">
          <div className="space-y-5">
            <ModelSection spec={spec} agent={agent} catalogue={catalogue.data} />
            <ToolsSection spec={spec} />
          </div>
          <div className="space-y-5">
            <KnowledgeSection spec={spec} bases={bases.data} />
            <SkillsSection spec={spec} skills={skills.data} />
            <MemorySection spec={spec} stores={stores.data} />
            <LimitsSection spec={spec} />
            <GuardrailsSection spec={spec} href={`${base}?tab=guardrails`} />
          </div>
        </div>
        <p className="flex flex-wrap gap-x-4 text-sm">
          <Link
            href={`${base}?tab=definition`}
            className="underline"
            data-testid="composition-definition-link"
          >
            {t("agents.composition.everyField")}
          </Link>
          <Link
            href={`${base}?tab=access`}
            className="underline"
            data-testid="composition-access-link"
          >
            {t("agents.composition.reachesInProject")}
          </Link>
        </p>
      </div>
    </Card>
  );
}

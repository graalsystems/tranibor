// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { ModelLabel } from "@/components/model-label";
import {
  Alert,
  Badge,
  Card,
  Empty,
  ErrorNote,
  Field,
  LEGENDE,
  ReadState,
  Select,
} from "@/components/ui";
import { agentExportUrl, api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { BY_SIZE, resolveModel, type ResolvedModel } from "@/lib/model-resolution";
import { reachability } from "@/lib/outposts";
import type {
  AgentAccess,
  AgentAccessItem,
  AgentAccessOrigin,
  AgentAccessOutpost,
  AgentAccessTool,
  AgentComponent,
  ModelCatalogue,
} from "@/lib/types";

/**
 * What an agent reaches in one project, in the five components of its definition (ADR 0127, S60-03):
 * instructions, model, tools, knowledge, memory. The API resolves it (`GET /agents/{slug}/access`); this
 * only says it, never derives it. Each line carries where it comes from, in words, not by colour alone.
 */

const ORIGIN: Record<
  AgentAccessOrigin,
  { label: MessageKey; tone: "ok" | "neutral" | "accent" | "danger" }
> = {
  agent: { label: "agents.access.origin.agent", tone: "accent" },
  project: { label: "agents.inheritedLower", tone: "neutral" },
  frame: { label: "agents.access.origin.frame", tone: "neutral" },
  refused: { label: "agents.common.refusedLower", tone: "danger" },
};

const COMPONENT_LABEL: Record<AgentComponent, MessageKey> = {
  instructions: "agents.access.component.instructions",
  model: "agents.access.component.model",
  tools: "agents.access.component.tools",
  knowledge: "agents.access.component.knowledge",
  memory: "agents.access.component.memory",
};

const SOURCES: Array<{ id: AgentAccessTool["source"]; label: MessageKey }> = [
  { id: "frame", label: "agents.access.source.frame" },
  { id: "catalogue", label: "agents.toolSource.catalogue" },
  { id: "extension", label: "agents.toolSource.extensions" },
  { id: "connector", label: "agents.access.source.connectors" },
  { id: "web", label: "agents.toolSource.web" },
];

export function OriginBadge({ origin }: { origin: AgentAccessOrigin }) {
  const { t } = useMessages();
  const o = ORIGIN[origin];
  return (
    <Badge tone={o.tone} data-testid={`origin-${origin}`}>
      {t(o.label)}
    </Badge>
  );
}

function Why({ reason }: { reason?: string | null }) {
  return reason ? (
    <span className="block text-xs text-ink-muted">{reason}</span>
  ) : null;
}

/**
 * Where a connector tool reached through an outpost lives (ADR 0149 §10): the outpost and the alias, and
 * whether it would answer now. Offline, a call fails at once: the person reads it before a run.
 */
function AtOutpost({ outpost }: { outpost: AgentAccessOutpost }) {
  const { t } = useMessages();
  return (
    <span
      className="flex basis-full flex-wrap items-baseline gap-x-2 text-xs text-ink-muted"
      data-testid="tool-outpost"
    >
      <span>
        {outpost.name ? (
          <>
            {t("agents.access.atOutpost")}{" "}
            <code data-verbatim>{outpost.name}</code>
          </>
        ) : (
          t("agents.access.noOutpost")
        )}
        , alias <code data-verbatim>{outpost.endpoint}</code>
      </span>
      {reachability(outpost).map((said) => (
        <Badge key={said.label} tone={said.tone} variant="plain">
          {said.label}
        </Badge>
      ))}
    </span>
  );
}

function ToolRow({ tool }: { tool: AgentAccessTool }) {
  return (
    <li
      className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-sm"
      data-testid={`tool-${tool.source}-${tool.name}`}
    >
      <span className="font-mono">{tool.name}</span>
      <OriginBadge origin={tool.origin} />
      {tool.access && (
        <span className="text-xs text-ink-muted">{tool.access}</span>
      )}
      <Why reason={tool.reason} />
      {tool.outpost && <AtOutpost outpost={tool.outpost} />}
    </li>
  );
}

function ItemList({
  items,
  empty,
  testid,
}: {
  items: AgentAccessItem[];
  empty: string;
  testid: string;
}) {
  if (items.length === 0)
    return <p className="text-sm text-ink-muted">{empty}</p>;
  return (
    <ul className="space-y-1" data-testid={testid}>
      {items.map((item) => (
        <li
          key={item.name}
          className="flex flex-wrap items-baseline gap-x-2 text-sm"
        >
          <span className="font-mono">{item.name}</span>
          <OriginBadge origin={item.origin} />
          {item.mode && (
            <span className="text-xs text-ink-muted">{item.mode}</span>
          )}
          <Why reason={item.reason} />
        </li>
      ))}
    </ul>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-1.5">
      <h3 className={LEGENDE}>{title}</h3>
      {children}
    </section>
  );
}

/** The catalogue's row for the resolved model, with the profile the version asked for as its alias. */
function labelRow(
  requested: string,
  resolved: string | null | undefined,
  catalogue: ModelCatalogue | undefined,
): ResolvedModel | null {
  if (!resolved || !catalogue) return null;
  const row = resolveModel(resolved, catalogue)[0];
  if (!row?.known) return null;
  const profile =
    requested.startsWith("profile:") && requested !== BY_SIZE
      ? requested.slice("profile:".length)
      : null;
  return { ...row, profile };
}

/** The five components of one resolved access. */
export function AccessBody({
  access,
  org,
}: {
  access: AgentAccess;
  /** The organisation whose model catalogue names the model behind the resolved one. */
  org?: string;
}) {
  const { t } = useMessages();
  const byToolSource = (source: AgentAccessTool["source"]) =>
    access.tools.filter((tool) => tool.source === source);
  const model = access.model;
  // The model behind the resolved name, said the way the agent's other pages say it (OR-1204-03).
  const catalogue = useQuery({
    queryKey: ["model-catalogue", org],
    queryFn: () => api.modelCatalogue(org!),
    retry: false,
    enabled: Boolean(org) && Boolean(model.resolved),
  });
  const label = labelRow(model.requested, model.resolved, catalogue.data);
  return (
    <div className="space-y-4" data-testid="agent-access">
      {access.complete ? (
        <p className="text-xs text-ink-muted" data-testid="access-complete">
          {t("agents.access.complete", { project: access.project })}
        </p>
      ) : (
        <Alert tone="warn" title={t("agents.access.incomplete")}>
          <p data-testid="access-inherits">
            {t("agents.access.inherits", {
              project: access.project,
              components: access.inherits
                .map((c) => t(COMPONENT_LABEL[c]))
                .join(", "),
            })}
          </p>
        </Alert>
      )}
      <Group title={t("agents.builtin.model")}>
        <p
          className="flex flex-wrap items-center gap-x-2 text-sm"
          data-testid="access-model"
        >
          {label && <ModelLabel row={label} />}
          <span className="font-mono text-xs text-ink-muted">
            {model.requested}
          </span>
          <span aria-hidden="true" className="text-xs text-ink-muted">
            {"→"}
          </span>
          <span className="sr-only">{t("agents.access.resolvesTo")}</span>
          <span className="font-mono text-xs text-ink-muted">
            {model.resolved ?? t("agents.access.notResolved")}
          </span>
          <OriginBadge origin={model.origin} />
          <Why reason={model.reason} />
        </p>
      </Group>
      <Group title={t("agents.mcpClients.tools")}>
        <div className="space-y-3" data-testid="access-tools">
          {SOURCES.map(({ id, label }) => {
            const tools = byToolSource(id);
            return (
              <div key={id} data-testid={`source-${id}`}>
                <p className="text-sm font-medium">{t(label)}</p>
                {tools.length === 0 ? (
                  <p className="text-xs text-ink-muted">
                    {t("agents.access.none")}
                  </p>
                ) : (
                  <ul className="space-y-1 pl-3">
                    {tools.map((tool) => (
                      <ToolRow
                        key={`${tool.source}:${tool.name}`}
                        tool={tool}
                      />
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
        </div>
      </Group>
      <Group title={t("agents.access.knowledge")}>
        <ItemList
          items={access.knowledge}
          empty={t("agents.access.noKnowledge")}
          testid="access-knowledge"
        />
      </Group>
      <Group title={t("agents.builtin.memory")}>
        <ItemList
          items={access.memories}
          empty={t("agents.access.noMemory")}
          testid="access-memories"
        />
      </Group>
      {access.guardrails && (
        <Group title={t("agents.guardrails.title")}>
          {/* The guardrails have their own tab (OR-1204-01): said once, with where each comes from. */}
          <p className="text-sm" data-testid="access-guardrails-link">
            <Link
              href={`/agents/${encodeURIComponent(access.agent)}?tab=guardrails&project=${encodeURIComponent(access.project)}`}
              className="underline"
            >
              {t("agents.guardrails.seeTab", { project: access.project })}
            </Link>
          </p>
        </Group>
      )}
    </div>
  );
}

/**
 * The Access tab's card: pick a project (the one of `?project=`, else the first the person reads), then
 * read the access resolved for it. The choice is in the address, so a link names it.
 */
export function AgentAccessCard({
  org,
  slug,
  project,
  version,
}: {
  org: string;
  slug: string;
  project: string | null;
  version?: number;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const pathname = usePathname();
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const slugs = (projects.data?.items ?? []).map((p) => p.slug);
  const chosen =
    project && slugs.includes(project) ? project : (slugs[0] ?? null);
  const access = useQuery({
    queryKey: ["agent-access", org, slug, chosen, version ?? null],
    queryFn: () => api.agentAccess(org, slug, chosen!, version),
    enabled: chosen != null,
    retry: false,
  });
  function choose(next: string) {
    const query = new URLSearchParams({ tab: "access", project: next });
    if (version != null) query.set("version", String(version));
    router.replace(`${pathname}?${query}`);
  }
  return (
    <Card title={t("agents.access.title")}>
      <div className="space-y-4">
        <Field
          label={t("agents.trial.project")}
          hint={t("agents.access.projectHint")}
        >
          {(props) => (
            <Select
              {...props}
              value={chosen ?? ""}
              disabled={slugs.length === 0}
              onChange={(e) => choose(e.target.value)}
            >
              {slugs.length === 0 && <option value="">—</option>}
              {(projects.data?.items ?? []).map((p) => (
                <option key={p.slug} value={p.slug}>
                  {p.name ? `${p.name} (${p.slug})` : p.slug}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {projects.error ? (
          <ErrorNote>{String(projects.error)}</ErrorNote>
        ) : projects.data && chosen == null ? (
          <Empty>{t("agents.access.noProject")}</Empty>
        ) : (
          <>
            <ReadState lecture={access} quoi="what it reaches" />
            {access.data && <AccessBody access={access.data} org={org} />}
            {chosen != null && (
              <p
                className="flex flex-wrap items-baseline gap-x-3 text-sm"
                data-testid="access-export"
              >
                <span className="text-ink-muted">{t("agents.access.export")}</span>
                <a
                  href={agentExportUrl(org, slug, "markdown", chosen, version)}
                  download
                  className="underline"
                  data-testid="access-export-sheet"
                >
                  {t("agents.access.exportSheet")}
                </a>
                <a
                  href={agentExportUrl(org, slug, "json", chosen, version)}
                  download
                  className="underline"
                  data-testid="access-export-json"
                >
                  {t("agents.access.exportDocument")}
                </a>
              </p>
            )}
          </>
        )}
      </div>
    </Card>
  );
}

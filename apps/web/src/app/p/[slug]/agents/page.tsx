// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import {
  implicitFromApi,
  versionSummary,
  actorSlug,
  actorVersion,
  type AgentImplicite,
} from "@/components/agents/registry";
import { ScopeBadge } from "@/components/agents/governance";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import {
  Badge,
  Button,
  Card,
  Disclosure,
  ErrorNote,
  Select,
  buttonClasses,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import { useSession } from "@/lib/session";
import type { Agent, ProjectAgent, WorkflowAgent } from "@/lib/types";
import { BuiltinAgentOfActor } from "@/components/agents/builtin-agent";
import { rich } from "@/components/project/rich";
import { useMessages } from "@/lib/i18n";

/**
 * A project's agents: the ones it pins (a version from the registry, which its overrides can
 * only tighten) and the implicit agents of its workflows, to be registered.
 */
export default function ProjectAgentsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { org } = useSession();
  const { t } = useMessages();
  // The server pages the pins (ADR 0206): every page is read before the table (ADR 0265 §6), a
  // project pins a handful.
  const pins = useQuery({
    queryKey: ["project-agents", slug],
    queryFn: () => allPins(slug),
  });
  const pinned = pins.data;
  const registre = useQuery({
    queryKey: ["agents", org],
    queryFn: () => api.agents(org),
  });
  const implicites = useQuery({
    queryKey: ["implicit-agents", slug],
    queryFn: () => api.implicitAgents(slug),
  });
  // A project's own agents come first; a personal agent, or another project's, cannot be pinned here (ADR 0061).
  const own = (registre.data ?? []).filter(
    (a) => a.scope === "project" && a.project === slug,
  );
  return (
    <div className="space-y-6">
      <AgentsThisProjectRuns projet={slug} />
      <ProjectChannel projet={slug} />
      <Card title={t("project.agents.projectAgents")}>
        <div className="space-y-3">
          <p className="text-sm text-ink-muted">
            {t("project.agents.ownLead")}
          </p>
          {own.length === 0 ? (
            <p
              className="text-sm text-ink-muted"
              data-testid="project-owned-none"
            >
              {t("project.agents.noneYet")}
              {(implicites.data ?? []).length > 0 && (
                <>
                  {" "}
                  {rich(
                    t(
                      (implicites.data ?? []).length > 1
                        ? "project.agents.builtinMany"
                        : "project.agents.builtinOne",
                      {
                        count: (implicites.data ?? []).length,
                      },
                    ),
                    {
                      link: (
                        <a href="#implicit-agents" className="underline">
                          {t("project.agents.seeImplicit")}
                        </a>
                      ),
                    },
                  )}
                </>
              )}
            </p>
          ) : (
            <ul className="space-y-2" data-testid="project-owned">
              {own.map((a) => (
                <li
                  key={a.slug}
                  className="flex flex-wrap items-center gap-3 text-sm"
                >
                  <Link
                    href={`/agents/${a.slug}`}
                    className="font-medium hover:underline"
                  >
                    {a.display_name}
                  </Link>
                  <ScopeBadge agent={a} />
                  <Badge tone="neutral">v{a.latest_version}</Badge>
                  {a.forked_from && (
                    <span className="text-xs text-ink-muted">
                      {t("project.agents.forkedFrom", {
                        slug: a.forked_from.slug,
                        version: a.forked_from.version,
                      })}
                      {a.forked_from.behind ? t("project.agents.behind") : ""}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
          <Link
            href={`/agents/new?scope=project&project=${slug}`}
            className={buttonClasses("secondary", "sm")}
          >
            {t("project.agents.newProjectAgent")}
          </Link>
        </div>
      </Card>
      <Card title={t("project.agents.pinned")}>
        {pins.error ? (
          <ErrorNote>{String(pins.error)}</ErrorNote>
        ) : !pinned ? (
          <p className="text-sm text-ink-muted">
            {t("project.agents.reading")}
          </p>
        ) : (
          <PinsTable projet={slug} pins={pinned} />
        )}
      </Card>
      <Implicites projet={slug} org={org} registre={registre.data ?? []} />
    </div>
  );
}

/** Which channel of the agents the project runs when it pins nothing (S40-02, ADR 0071). */
function ProjectChannel({ projet }: { projet: string }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const lu = useQuery({
    queryKey: ["project-agent-channel", projet],
    queryFn: () => api.projectAgentChannel(projet),
    retry: false,
  });
  const [refuse, setRefuse] = useState<string | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  async function changer(channel: "stable" | "candidate") {
    setErreur(null);
    try {
      await api.setProjectAgentChannel(projet, channel);
      await client.invalidateQueries({
        queryKey: ["project-agent-channel", projet],
      });
      await client.invalidateQueries({ queryKey: ["agent-exposure"] });
    } catch (cause) {
      // The API's sentence stays, and the control is held back: the person cannot do this here.
      if (cause instanceof ApiError && cause.status === 403)
        setRefuse(cause.message);
      else
        setErreur(
          cause instanceof Error ? cause.message : t("project.agents.refused"),
        );
    }
  }
  if (lu.error) return null;
  const canal = lu.data?.channel ?? "stable";
  return (
    <Card title={t("project.agents.channelTitle")}>
      <div className="space-y-2 text-sm" data-testid="project-channel">
        <label className="flex flex-wrap items-center gap-2">
          <span>{t("project.agents.runs")}</span>
          <Select
            aria-label={t("project.agents.channelLabel")}
            value={canal}
            disabled={!lu.data || refuse != null}
            onChange={(e) =>
              void changer(e.target.value as "stable" | "candidate")
            }
          >
            <option value="stable">{t("project.agents.production")}</option>
            <option value="candidate">{t("project.agents.testing")}</option>
          </Select>
        </label>
        <p className="text-xs text-ink-muted">
          {canal === "candidate"
            ? t("project.agents.candidateNote")
            : t("project.agents.stableNote")}
        </p>
        {refuse && (
          <p
            className="text-xs text-ink-muted"
            data-testid="project-channel-refused"
          >
            {refuse}
          </p>
        )}
        {erreur && <ErrorNote>{erreur}</ErrorNote>}
      </div>
    </Card>
  );
}

/** Every pin of a project, page after page (ADR 0206). */
async function allPins(slug: string): Promise<ProjectAgent[]> {
  const rows: ProjectAgent[] = [];
  let cursor: string | undefined;
  for (;;) {
    const page = await api.projectAgents(slug, { cursor, limit: 200 });
    rows.push(...page.items);
    if (!page.meta.has_more || !page.meta.next_cursor) return rows;
    cursor = page.meta.next_cursor;
  }
}

function tightened(pin: ProjectAgent): boolean {
  return Object.values(pin.overrides ?? {}).some((value) => value != null);
}

/**
 * The project's pins (rule A, ADR 0265): agent, revision, what it follows, whether the project tightened
 * it, and what a run gets; searchable, sortable, in pages; a row opens the agent. Ticked pins are unpinned
 * once confirmed (what is lost said first); Pin an agent opens `/p/<slug>/agents/pin`.
 */
function PinsTable({ projet, pins }: { projet: string; pins: ProjectAgent[] }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  const follows = (pin: ProjectAgent) =>
    pin.channel === "candidate"
      ? t("project.agents.followsTesting")
      : pin.channel === "stable"
        ? t("project.agents.followsProduction")
        : t("project.agents.fixedRevision");
  const columns: DataColumn<ProjectAgent>[] = [
    {
      key: "agent",
      header: t("project.agents.agent"),
      cell: (pin) => <span data-verbatim>{pin.agent}</span>,
      sortValue: (pin) => pin.agent,
    },
    {
      key: "version",
      header: t("project.agents.revision"),
      cell: (pin) => <Badge tone="neutral">v{pin.version}</Badge>,
      sortValue: (pin) => pin.version,
    },
    {
      key: "follows",
      header: t("project.agents.follow"),
      cell: (pin) => (
        <Badge tone={pin.channel ? "agent" : "neutral"} data-testid="pin-mode">
          {follows(pin)}
        </Badge>
      ),
      sortValue: (pin) => follows(pin),
    },
    {
      key: "tightened",
      header: t("project.agents.tightened"),
      cell: (pin) =>
        tightened(pin) ? (
          <Badge tone="warn">{t("project.agents.tightened")}</Badge>
        ) : null,
      sortValue: (pin) => (tightened(pin) ? 1 : 0),
    },
    {
      key: "effective",
      header: t("project.agents.effective"),
      cell: (pin) => (
        <span className="text-xs text-ink-muted">
          {versionSummary(pin.effective, t)}
        </span>
      ),
    },
  ];
  const bulkActions: BulkAction<ProjectAgent>[] = [
    {
      key: "unpin",
      label: t("project.agents.unpin"),
      tone: "danger",
      confirm: (rows) =>
        t(
          rows.some(tightened)
            ? "project.agents.unpinManyTightened"
            : "project.agents.unpinMany",
          { n: rows.length, agents: rows.map((pin) => pin.agent).join(", ") },
        ),
      run: async (rows) => {
        setOutcome(null);
        setOutcome(
          await onEach(
            rows,
            (pin) => pin.agent,
            (pin) => api.unpinProjectAgent(projet, pin.agent),
          ),
        );
        await client.invalidateQueries({
          queryKey: ["project-agents", projet],
        });
      },
    },
  ];
  return (
    <div className="space-y-3">
      {outcome && <BulkOutcomeNote outcome={outcome} testId="pins-outcome" />}
      <DataTable
        rows={pins}
        columns={columns}
        rowKey={(pin) => pin.agent}
        searchText={(pin) =>
          [pin.agent, `v${pin.version}`, follows(pin)].join(" ")
        }
        searchPlaceholder={t("project.agents.searchPins")}
        rowHref={(pin) => `/agents/${encodeURIComponent(pin.agent)}`}
        bulkActions={bulkActions}
        createHref={`/p/${encodeURIComponent(projet)}/agents/pin`}
        createLabel={t("project.agents.pinTitle")}
        caption={t("project.agents.pinned")}
        testId="pins"
        initialSort={{ key: "agent", direction: "asc" }}
        empty={
          <>
            <strong>{t("project.agents.nothingPinned")}</strong>{" "}
            {t("project.agents.nothingPinnedText")}
          </>
        }
      />
    </div>
  );
}

/** The `agent` actors of the project's workflows that name no agent from the registry. */
function Implicites({
  projet,
  org,
  registre,
}: {
  projet: string;
  org: string;
  registre: Agent[];
}) {
  // One request: the API reads the active workflows (S30-04) — it was one request per workflow.
  const { t } = useMessages();
  const lecture = useQuery({
    queryKey: ["implicit-agents", projet],
    queryFn: () => api.implicitAgents(projet),
  });
  const implicites = implicitFromApi(lecture.data ?? []);
  return (
    <Card title={t("project.agents.implicit")} id="implicit-agents">
      <div className="space-y-3">
        <p className="text-sm text-ink-muted">
          {rich(t("project.agents.implicitLead"), {
            code: <code>agent: its-slug</code>,
          })}
        </p>
        {implicites.length === 0 ? (
          <p className="text-sm text-ink-muted">
            {t("project.agents.implicitNone")}
          </p>
        ) : (
          <ul className="space-y-2" data-testid="implicit">
            {implicites.map((implicite) => (
              <Implicite
                key={`${implicite.workflow}/${implicite.acteur}`}
                projet={projet}
                org={org}
                implicite={implicite}
                pris={registre}
              />
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function Implicite({
  projet,
  org,
  implicite,
  pris,
}: {
  projet: string;
  org: string;
  implicite: AgentImplicite;
  pris: Agent[];
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [fait, setFait] = useState<string | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const slug = actorSlug(implicite.acteur);
  const already = pris.some((a) => a.slug === slug);
  async function enregistrer() {
    setErreur(null);
    // What the built-in agent ran, as instructions: without them the registered agent had nothing to edit.
    const builtin = implicite.role
      ? await api
          .describeBuiltinAgent(projet, {
            role: implicite.role,
            model: implicite.model,
            backend: implicite.backend,
            max_turns: implicite.max_turns,
            max_minutes: implicite.max_minutes,
          })
          .catch(() => null)
      : null;
    const instructions = builtin?.instructions_template ?? null;
    try {
      await api.createAgent(org, {
        slug,
        kind: "internal",
        display_name: implicite.acteur,
        description: `Registered from the ${implicite.workflow} workflow${implicite.role ? ` (role ${implicite.role})` : ""}`,
        spec: actorVersion(implicite, instructions),
      });
      setFait(
        t(
          instructions
            ? "project.agents.registeredWith"
            : "project.agents.registeredWithout",
          {
            role: implicite.role ?? "",
            workflow: implicite.workflow,
            actor: implicite.acteur,
            slug,
          },
        ),
      );
      await client.invalidateQueries({ queryKey: ["agents", org] });
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("project.agents.registrationRefused"),
      );
    }
  }
  return (
    <li className="flex flex-wrap items-center gap-3 text-sm">
      <span className="font-medium" data-verbatim>
        {implicite.acteur}
      </span>
      <span className="text-xs text-ink-muted" data-verbatim>
        {implicite.workflow}
        {implicite.role
          ? t("project.agents.role", { role: implicite.role })
          : ""}
        {implicite.model ? ` · ${implicite.model}` : ""}
      </span>
      <span className="ml-auto">
        {fait ? (
          <span role="status" className="text-xs">
            {fait}
          </span>
        ) : already ? (
          <span className="text-xs text-ink-muted">
            {rich(t("project.agents.exists"), {
              slug: (
                <Link href={`/agents/${slug}`} className="underline">
                  {slug}
                </Link>
              ),
            })}
          </span>
        ) : (
          <Button size="sm" onClick={() => void enregistrer()}>
            {t("project.agents.register")}
          </Button>
        )}
      </span>
      {erreur && <ErrorNote>{erreur}</ErrorNote>}
      <Disclosure
        title={t("project.agents.whatItRuns")}
        summary={t("project.agents.whatItRunsSummary")}
        className="w-full"
      >
        <BuiltinAgentOfActor
          projectSlug={projet}
          actor={implicite}
          linkToAgents={false}
        />
      </Disclosure>
    </li>
  );
}

/**
 * Every agent the project's workflows run, in one table (S47-39): the page had four cards — project,
 * pinned, implicit agents, the channel — and none said which agent carries which step. Each row is an
 * `agent` actor of an active workflow: the registry agent it names and the version a run loads, or the
 * built-in agent of its role.
 */
function AgentsThisProjectRuns({ projet }: { projet: string }) {
  const { t } = useMessages();
  const lu = useQuery({
    queryKey: ["workflow-agents", projet],
    queryFn: () => api.workflowAgents(projet),
    retry: false,
  });
  const refs = [
    ...new Set(
      (lu.data ?? [])
        .map((a) => a.agent)
        .filter((r): r is string => Boolean(r)),
    ),
  ].sort();
  const resolu = useQuery({
    queryKey: ["agent-resolution", projet, refs],
    queryFn: () => api.resolveProjectAgents(projet, refs),
    enabled: refs.length > 0,
    retry: false,
  });
  const parRef = new Map((resolu.data ?? []).map((r) => [r.ref, r]));
  const whatRuns = (a: WorkflowAgent) => {
    const slug = a.agent?.split("@")[0];
    const resolution = a.agent ? parRef.get(a.agent) : undefined;
    return (
      <>
        {slug && a.registered ? (
          <span className="inline-flex flex-wrap items-center gap-2">
            <Link href={`/agents/${slug}`} className="hover:underline">
              {resolution?.display_name ?? slug}
            </Link>
            {resolution?.status === "resolved" && (
              <Badge tone="neutral">
                v{resolution.version}
                {resolution.pinned ? t("project.agents.pinnedSuffix") : ""}
              </Badge>
            )}
            {resolution && resolution.status !== "resolved" && (
              <Badge tone="failed" variant="soft">
                {resolution.reason ?? resolution.status}
              </Badge>
            )}
          </span>
        ) : slug ? (
          <Badge tone="failed" variant="soft">
            {t("project.agents.notInRegistry", { slug })}
          </Badge>
        ) : (
          <span className="text-ink-muted">
            {rich(t("project.agents.builtin"), {
              playbook: a.role
                ? t("project.agents.playbook", { role: a.role })
                : "",
              link: (
                <a href="#implicit-agents" className="underline">
                  {t("project.agents.seeWhat")}
                </a>
              ),
            })}
          </span>
        )}
      </>
    );
  };
  const columns: DataColumn<WorkflowAgent>[] = [
    {
      key: "actor",
      header: t("project.agents.actor"),
      cell: (a) => <span data-verbatim>{a.actor}</span>,
      sortValue: (a) => a.actor,
    },
    {
      key: "workflow",
      header: t("project.agents.workflow"),
      cell: (a) => (
        <Link
          href={`/p/${projet}/workflows/${a.workflow}`}
          className="hover:underline"
        >
          {a.workflow}
        </Link>
      ),
      sortValue: (a) => a.workflow,
    },
    {
      key: "whatRuns",
      header: t("project.agents.whatRuns"),
      cell: whatRuns,
      sortValue: (a) => a.agent ?? a.role ?? "",
    },
    {
      key: "model",
      header: t("project.agents.model"),
      cell: (a) => {
        const slug = a.agent?.split("@")[0];
        return (
          <code className="text-xs">
            {slug && a.registered
              ? t("project.agents.agentOwn")
              : (a.model ?? "profile:by_size")}
          </code>
        );
      },
      sortValue: (a) => a.model,
    },
  ];
  if (lu.error || !lu.data) return null;
  return (
    <Card title={t("project.agents.thisProjectRuns")}>
      {lu.data.length === 0 ? (
        <p className="text-sm text-ink-muted">
          {t("project.agents.noAgentStep")}
        </p>
      ) : (
        <DataTable
          rows={lu.data}
          columns={columns}
          rowKey={(a) => `${a.workflow}/${a.actor}`}
          searchText={(a) =>
            [
              a.actor,
              a.workflow,
              a.agent ?? "",
              a.role ?? "",
              a.model ?? "",
            ].join(" ")
          }
          searchPlaceholder={t("project.agents.searchRuns")}
          rowHref={(a) => {
            const slug = a.agent?.split("@")[0];
            return slug && a.registered
              ? `/agents/${encodeURIComponent(slug)}`
              : null;
          }}
          caption={t("project.agents.thisProjectRuns")}
          testId="project-agents"
          initialSort={{ key: "workflow", direction: "asc" }}
        />
      )}
    </Card>
  );
}

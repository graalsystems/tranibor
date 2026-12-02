// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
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
import {
  Badge,
  Button,
  Card,
  Disclosure,
  Empty,
  ErrorNote,
  Input,
  Select,
  TBody,
  TD,
  TH,
  THead,
  TR,
  Table,
  buttonClasses,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { Agent, ProjectAgent, WorkflowAgent } from "@/lib/types";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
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
  // The server pages the pins (ADR 0206): "More" asks for the next page by its cursor.
  const pins = useInfiniteQuery({
    queryKey: ["project-agents", slug],
    queryFn: ({ pageParam }) =>
      api.projectAgents(slug, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const pinned = pins.data?.pages.flatMap((page) => page.items);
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
  const pinnable = (registre.data ?? []).filter(
    (a) =>
      a.status === "active" &&
      a.scope !== "personal" &&
      !(a.scope === "project" && a.project !== slug),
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
        ) : pinned.length === 0 ? (
          <Empty title={t("project.agents.nothingPinned")}>
            {t("project.agents.nothingPinnedText")}
          </Empty>
        ) : (
          <>
            <ul className="space-y-3" data-testid="pins">
              {pinned.map((pin) => (
                <Pinned key={pin.agent} projet={slug} pin={pin} />
              ))}
            </ul>
            {pins.hasNextPage && (
              <div className="mt-3" data-testid="pins-more">
                <Button
                  size="sm"
                  disabled={pins.isFetchingNextPage}
                  onClick={() => void pins.fetchNextPage()}
                >
                  {pins.isFetchingNextPage
                    ? t("project.agents.reading")
                    : t("project.agents.more")}
                </Button>
              </div>
            )}
          </>
        )}
      </Card>
      <Epingler projet={slug} agents={pinnable} />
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

function Pinned({ projet, pin }: { projet: string; pin: ProjectAgent }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const resserre = Object.values(pin.overrides ?? {}).some(
    (value) => value != null,
  );
  return (
    <li className="flex flex-wrap items-center gap-3 text-sm">
      <Link
        href={`/agents/${pin.agent}`}
        className="font-medium hover:underline"
      >
        {pin.agent}
      </Link>
      <Badge tone="neutral">v{pin.version}</Badge>
      <Badge tone={pin.channel ? "agent" : "neutral"} data-testid="pin-mode">
        {pin.channel === "candidate"
          ? t("project.agents.followsTesting")
          : pin.channel === "stable"
            ? t("project.agents.followsProduction")
            : t("project.agents.fixedRevision")}
      </Badge>
      {resserre && <Badge tone="warn">{t("project.agents.tightened")}</Badge>}
      <span className="text-xs text-ink-muted">
        {versionSummary(pin.effective, t)}
      </span>
      <span className="ml-auto">
        <ConfirmedGesture
          question={t(
            resserre
              ? "project.agents.unpinQuestionTightened"
              : "project.agents.unpinQuestion",
            { agent: pin.agent },
          )}
          confirmer={t("project.agents.unpinConfirm", { agent: pin.agent })}
          action={async () => {
            await api.unpinProjectAgent(projet, pin.agent);
            await client.invalidateQueries({
              queryKey: ["project-agents", projet],
            });
          }}
        >
          {t("project.agents.unpin")}
        </ConfirmedGesture>
      </span>
    </li>
  );
}

/** Pin a version; its limits and budgets can only be lowered (the API refuses otherwise). */
function Epingler({ projet, agents }: { projet: string; agents: Agent[] }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [agent, setAgent] = useState("");
  const [version, setVersion] = useState("");
  const [mode, setMode] = useState<"stable" | "candidate" | "fixed">("stable");
  const [quotidien, setQuotidien] = useState("");
  const [tours, setTours] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const choisi = agents.find((a) => a.slug === agent);
  async function epingler() {
    setErreur(null);
    try {
      await api.pinProjectAgent(projet, agent, {
        ...(mode === "fixed"
          ? { version: Number(version || choisi?.latest_version || 1) }
          : { channel: mode }),
        overrides: {
          ...(quotidien ? { budget: { daily_usd: Number(quotidien) } } : {}),
          ...(tours ? { limits: { max_turns: Number(tours) } } : {}),
        },
      });
      setAgent("");
      setVersion("");
      setMode("stable");
      setQuotidien("");
      setTours("");
      await client.invalidateQueries({ queryKey: ["project-agents", projet] });
    } catch (cause) {
      setErreur(
        cause instanceof Error ? cause.message : t("project.agents.pinRefused"),
      );
    }
  }
  if (agents.length === 0) return null;
  return (
    <Card title={t("project.agents.pinTitle")}>
      <form
        className="grid gap-3 md:grid-cols-4"
        onSubmit={(event) => {
          event.preventDefault();
          void epingler();
        }}
      >
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">
            {t("project.agents.agent")}
          </span>
          <Select
            value={agent}
            onChange={(e) => {
              setAgent(e.target.value);
              setVersion("");
            }}
          >
            <option value="">—</option>
            {agents.map((a) => (
              <option key={a.slug} value={a.slug}>
                {a.display_name}
              </option>
            ))}
          </Select>
        </label>
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">
            {t("project.agents.follow")}
          </span>
          <Select
            value={mode}
            onChange={(e) => setMode(e.target.value as typeof mode)}
            disabled={!choisi}
          >
            <option value="stable">
              {t("project.agents.followProduction")}
            </option>
            <option value="candidate">
              {t("project.agents.followTesting")}
            </option>
            <option value="fixed">{t("project.agents.fixed")}</option>
          </Select>
        </label>
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">
            {t("project.agents.revision")}
          </span>
          <Select
            value={version}
            onChange={(e) => setVersion(e.target.value)}
            disabled={!choisi || mode !== "fixed"}
          >
            {Array.from(
              { length: choisi?.latest_version ?? 0 },
              (_, i) => (choisi?.latest_version ?? 0) - i,
            ).map((v) => (
              <option key={v} value={v}>
                v{v}
              </option>
            ))}
          </Select>
        </label>
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">
            {t("project.agents.dailyBudget")}
          </span>
          <Input
            type="number"
            min={0}
            step="0.5"
            value={quotidien}
            onChange={(e) => setQuotidien(e.target.value)}
          />
        </label>
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">
            {t("project.agents.maxTurns")}
          </span>
          <Input
            type="number"
            min={1}
            value={tours}
            onChange={(e) => setTours(e.target.value)}
          />
        </label>
        <div className="md:col-span-4">
          <Button type="submit" size="sm" disabled={!agent}>
            {t("project.agents.pin")}
          </Button>
        </div>
        {erreur && (
          <div className="md:col-span-4">
            <ErrorNote>{erreur}</ErrorNote>
          </div>
        )}
      </form>
    </Card>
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
  if (lu.error || !lu.data) return null;
  return (
    <Card title={t("project.agents.thisProjectRuns")}>
      {lu.data.length === 0 ? (
        <p className="text-sm text-ink-muted">
          {t("project.agents.noAgentStep")}
        </p>
      ) : (
        <Table data-testid="project-agents">
          <THead>
            <TR>
              <TH>{t("project.agents.actor")}</TH>
              <TH>{t("project.agents.workflow")}</TH>
              <TH>{t("project.agents.whatRuns")}</TH>
              <TH>{t("project.agents.model")}</TH>
            </TR>
          </THead>
          <TBody>
            {lu.data.map((a: WorkflowAgent) => {
              const slug = a.agent?.split("@")[0];
              const resolution = a.agent ? parRef.get(a.agent) : undefined;
              return (
                <TR key={`${a.workflow}/${a.actor}`}>
                  <TD className="font-medium">{a.actor}</TD>
                  <TD>
                    <Link
                      href={`/p/${projet}/workflows/${a.workflow}`}
                      className="hover:underline"
                    >
                      {a.workflow}
                    </Link>
                  </TD>
                  <TD>
                    {slug && a.registered ? (
                      <span className="inline-flex flex-wrap items-center gap-2">
                        <Link
                          href={`/agents/${slug}`}
                          className="hover:underline"
                        >
                          {resolution?.display_name ?? slug}
                        </Link>
                        {resolution?.status === "resolved" && (
                          <Badge tone="neutral">
                            v{resolution.version}
                            {resolution.pinned
                              ? t("project.agents.pinnedSuffix")
                              : ""}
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
                  </TD>
                  <TD>
                    <code className="text-xs">
                      {slug && a.registered
                        ? t("project.agents.agentOwn")
                        : (a.model ?? "profile:by_size")}
                    </code>
                  </TD>
                </TR>
              );
            })}
          </TBody>
        </Table>
      )}
    </Card>
  );
}

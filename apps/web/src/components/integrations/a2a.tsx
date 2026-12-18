// SPDX-License-Identifier: Apache-2.0
"use client";

import { ProjectPicker } from "@/components/pickers/directory";
import { useQueries, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { DocsLink } from "@/components/docs-link";
import { MachineAccounts } from "@/components/project-settings/machine-accounts";
import {
  Alert,
  Button,
  Card,
  Code,
  ErrorNote,
  Select,
  tabClasses,
} from "@/components/ui";
import { api } from "@/lib/api";
import { notArchived } from "@/lib/archived-projects";
import {
  a2aEndpoint,
  a2aBlock,
  a2aSnippets,
  exposureOf,
  machineCommands,
  personalTokenCommand,
  revokeCommand,
  type Exposure,
  type SnippetId,
} from "@/lib/a2a-snippets";
import type { DocSlug } from "@/lib/docs";
import { a2aCardUrl, a2aFileLimit, formatMiB } from "@/lib/integrations";
import { canManageMembers } from "@/lib/memberships";
import type { ApiTokenCreated, MachineAccount, ProjectDto } from "@/lib/types";
import { useMessages } from "@/lib/i18n";
import type { MessageKey } from "@/lib/i18n";
import { rich } from "@/components/assistants/rich";
import { Extrait } from "./panel";

type Served = Extract<Exposure, { exposed: true }>;

/**
 * An application or another agent starts a workflow over the A2A door (ADR 0078, S62-11): the steps of
 * the guide, with this instance's values. Which workflows are served, who calls (an application's own
 * account, ADR 0131, or a token of one's own to try it), the calls to paste, and where the work shows.
 *
 * At the organisation's scale (`projet` absent) every project is listed and one is chosen for the
 * account; in a project, that project only.
 */
export function A2aIntegration({
  org,
  projet,
}: {
  org: string;
  projet?: string;
}) {
  const { t } = useMessages();
  const infos = useQuery({
    queryKey: ["integrations"],
    queryFn: () => api.integrations(),
    staleTime: Infinity,
  });
  const listed = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const me = useQuery({
    queryKey: ["me"],
    queryFn: () => api.me(),
    retry: false,
  });
  const projects = (listed.data?.items ?? []).filter(
    (project) => notArchived(project) && (!projet || project.slug === projet),
  );

  const summaries = useQueries({
    queries: projects.map((project) => ({
      queryKey: ["workflows", project.slug],
      queryFn: () => api.workflows(project.slug),
    })),
  });
  const pairs = projects.flatMap((project, index) =>
    (summaries[index]?.data ?? []).map((summary) => ({
      project: project.slug,
      name: summary.name,
    })),
  );
  // The same keys as a workflow's own pages: a definition read here is not read again there.
  const definitions = useQueries({
    queries: pairs.map((pair) => ({
      queryKey: ["workflow", pair.project, pair.name],
      queryFn: () => api.workflowNamed(pair.project, pair.name),
    })),
  });
  const exposures = new Map<string, Exposure[]>();
  pairs.forEach((pair, index) => {
    const definition = definitions[index]?.data;
    if (!definition) return;
    exposures.set(pair.project, [
      ...(exposures.get(pair.project) ?? []),
      exposureOf(pair.project, definition),
    ]);
  });
  // Everything read: before that, "nothing is served" would be said of what is still loading.
  const loaded =
    Boolean(listed.data) &&
    summaries.every((query) => query.data) &&
    definitions.every((query) => query.data);
  const servedIn = (slug: string): Served[] =>
    (exposures.get(slug) ?? []).filter(
      (exposure): exposure is Served => exposure.exposed,
    );

  const [chosenProject, setChosenProject] = useState<string | null>(null);
  const project =
    projects.find((p) => p.slug === chosenProject) ??
    projects.find((p) => servedIn(p.slug).length > 0) ??
    projects[0] ??
    null;
  const [chosenSkill, setChosenSkill] = useState<string | null>(null);
  const skills = project ? servedIn(project.slug) : [];
  const skill =
    skills.find((s) => s.skillId === chosenSkill) ?? skills[0] ?? null;

  const [token, setToken] = useState<{ value: string; who: string } | null>(
    null,
  );
  const [application, setApplication] = useState<MachineAccount | null>(null);

  const origin = infos.data?.mcp_url ?? "";
  const card = infos.data ? a2aCardUrl(infos.data.mcp_url, org) : "…";
  const endpoint = infos.data ? a2aEndpoint(infos.data.mcp_url, org) : "…";
  const qualified = project ? `${project.org}:${project.slug}` : null;
  const memberships = me.data?.memberships ?? [];
  const mayManage = project
    ? canManageMembers(memberships, org, project.slug)
    : false;

  return (
    <div className="space-y-6" data-testid="a2a-integration">
      <Card title={t("assistants.a2a.title")}>
        <div className="space-y-2 text-sm">
          <p className="text-ink-muted">
            {t("assistants.a2a.intro")}{" "}
            <DocsLink slug="integrate/a2a" testId="a2a-guide">
              {t("assistants.a2a.guide")}
            </DocsLink>
          </p>
          <p className="break-all">
            {rich(t("assistants.a2a.card"), {
              url: <Code data-testid="a2a-card-url">{card}</Code>,
            })}
          </p>
          <p className="break-all">
            {rich(t("assistants.a2a.endpoint"), {
              url: <Code data-testid="a2a-endpoint">{endpoint}</Code>,
            })}
          </p>
        </div>
      </Card>

      <Step n={1} title={t("assistants.a2a.step1")} docs={["integrate/a2a"]}>
        <p className="text-sm text-ink-muted">
          {rich(t("assistants.a2a.step1Intro"), { key: <Code>a2a:</Code> })}
        </p>
        {listed.error && <ErrorNote>{String(listed.error)}</ErrorNote>}
        {listed.data && projects.length === 0 && (
          <p className="text-sm">{t("assistants.a2a.noProject")}</p>
        )}
        {projects.map((p) => (
          <ProjectWorkflows
            key={p.slug}
            project={p}
            exposures={exposures.get(p.slug)}
            showName={!projet}
          />
        ))}
      </Step>

      <Step n={2} title={t("assistants.a2a.step2")} docs={["integrate/a2a"]}>
        {!projet && projects.length > 1 && (
          <label className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-ink-muted">
              {t("assistants.a2a.projectCalled")}
            </span>
            <ProjectPicker
              org={org}
              always
              only={projects.map((p) => p.slug)}
              aria-label={t("assistants.a2a.projectCalled")}
              value={project?.slug ?? ""}
              onChange={(slug) => {
                setChosenProject(slug);
                setChosenSkill(null);
                setApplication(null);
              }}
              className="w-64"
            />
          </label>
        )}
        <p className="text-sm text-ink-muted">
          {rich(t("assistants.a2a.application"), {
            who: (
              <strong className="text-ink">
                {t("assistants.a2a.anApplication")}
              </strong>
            ),
          })}
        </p>
        {project &&
          (me.data && !mayManage ? (
            <Alert
              tone="warn"
              title={t("assistants.a2a.cannotTitle")}
              className="text-sm"
            >
              <span data-testid="a2a-cannot-manage">
                {rich(t("assistants.a2a.cannot"), {
                  project: <Code>{qualified}</Code>,
                  right: <Code>member:manage</Code>,
                })}
              </span>
            </Alert>
          ) : (
            me.data && (
              <MachineAccounts
                key={project.slug}
                slug={project.slug}
                onIssued={(account, issued) => {
                  setApplication(account);
                  setToken({ value: issued.token, who: account.display_name });
                }}
              />
            )
          ))}
        {qualified && (
          <details className="text-sm">
            <summary className="cursor-pointer text-ink-muted">
              {t("assistants.a2a.terminal")}
            </summary>
            <Extrait
              code={machineCommands(qualified)}
              testId="a2a-machine-commands"
            />
          </details>
        )}
        {listed.data && (
          <PersonalToken
            project={qualified}
            onIssued={(issued) => {
              setApplication(null);
              setToken({ value: issued.token, who: t("assistants.a2a.you") });
            }}
          />
        )}
      </Step>

      <Step
        n={3}
        title={t("assistants.a2a.step3")}
        docs={["integrate/a2a", "cli/install"]}
      >
        {skills.length > 1 && (
          <label className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-ink-muted">{t("assistants.a2a.skill")}</span>
            <Select
              aria-label={t("assistants.a2a.skill")}
              value={skill?.skillId ?? ""}
              onChange={(event) => setChosenSkill(event.target.value)}
              className="w-auto font-mono"
            >
              {skills.map((s) => (
                <option key={s.skillId} value={s.skillId}>
                  {s.skillId}
                </option>
              ))}
            </Select>
          </label>
        )}
        {loaded && !skill && (
          <p className="text-sm text-ink-muted" data-testid="a2a-no-skill">
            {rich(t("assistants.a2a.noSkill"), {
              project: project ? (
                <Code>{qualified}</Code>
              ) : (
                t("assistants.a2a.thisProject")
              ),
            })}
          </p>
        )}
        <p className="text-sm text-ink-muted">
          {token ? (
            <span data-testid="a2a-token-in-snippets">
              {t("assistants.a2a.tokenIn", { who: token.who })}
            </span>
          ) : (
            rich(t("assistants.a2a.placeholder"), {
              token: <Code>{"<token>"}</Code>,
            })
          )}
        </p>
        {infos.data && (
          <SnippetTabs
            origin={origin}
            org={org}
            skill={skill}
            token={token?.value ?? null}
          />
        )}
      </Step>

      <Step
        n={4}
        title={t("assistants.a2a.step4")}
        docs={["integrate/a2a", "use/work-items"]}
      >
        <ul
          className="ml-4 list-disc space-y-2 text-sm"
          data-testid="a2a-follow-up"
        >
          <li>
            {rich(t("assistants.a2a.followTask"), {
              board: project ? (
                <Link href={`/p/${project.slug}/board`}>
                  {t("assistants.a2a.board")}
                </Link>
              ) : (
                t("assistants.a2a.board")
              ),
              who: application
                ? rich(
                    t("assistants.a2a.whoApp", {
                      name: application.display_name,
                    }),
                    {
                      address: <Code>machine:{application.address}</Code>,
                    },
                  )
                : rich(t("assistants.a2a.whoAny"), {
                    address: <Code>machine:&lt;address&gt;</Code>,
                  }),
            })}
          </li>
          <li>
            {rich(t("assistants.a2a.followInput"), {
              state: <Code>input-required</Code>,
              url: <Code>decision_url</Code>,
              inbox: project ? (
                <Link href={`/p/${project.slug}/inbox`}>
                  {t("assistants.a2a.inbox")}
                </Link>
              ) : (
                t("assistants.a2a.inbox")
              ),
            })}
          </li>
          <li>
            {rich(t("assistants.a2a.followRevoke"), {
              settings: project ? (
                <Link href={`/p/${project.slug}/settings/people`}>
                  {t("assistants.a2a.settingsPath")}
                </Link>
              ) : (
                t("assistants.a2a.settingsPath")
              ),
              command: (
                <Code>
                  {revokeCommand(
                    qualified ?? "<org>:<project>",
                    application?.slug ?? "<application>",
                  )}
                </Code>
              ),
              tokens: (
                <Link href="/account#tokens">
                  {t("assistants.panel.myTokens")}
                </Link>
              ),
            })}
          </li>
        </ul>
      </Step>
    </div>
  );
}

/** What a step's documentation link says, when a step has more than one: two "Learn more" would be ambiguous. */
const STEP_DOCS_LABELS: Partial<Record<DocSlug, MessageKey>> = {
  "cli/install": "assistants.a2a.docsCli",
  "use/work-items": "assistants.a2a.docsWorkItems",
};

/** One step: its number, its title, and the documentation pages that say more. */
function Step({
  n,
  title,
  docs,
  children,
}: {
  n: number;
  title: string;
  docs: DocSlug[];
  children: ReactNode;
}) {
  const { t } = useMessages();
  return (
    <section aria-labelledby={`a2a-step-${n}`} data-testid={`a2a-step-${n}`}>
      <Card>
        <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
          <h2 id={`a2a-step-${n}`} className="text-base font-semibold">
            <span className="mr-2 text-ink-muted">{n}.</span>
            {title}
          </h2>
          <span className="flex flex-wrap gap-3">
            {docs.map((slug) => (
              <DocsLink key={slug} slug={slug} testId={`a2a-step-${n}-docs`}>
                {t(STEP_DOCS_LABELS[slug] ?? "assistants.a2a.learnMore")}
              </DocsLink>
            ))}
          </span>
        </div>
        <div className="space-y-3">{children}</div>
      </Card>
    </section>
  );
}

/** A project's workflows: served or not, the skill, what it takes, and how to open one that is not. */
function ProjectWorkflows({
  project,
  exposures,
  showName,
}: {
  project: ProjectDto;
  exposures: Exposure[] | undefined;
  showName: boolean;
}) {
  const { t } = useMessages();
  return (
    <div className="space-y-2" data-testid={`a2a-project-${project.slug}`}>
      {showName && <h3 className="text-sm font-medium">{project.name}</h3>}
      {!exposures ? (
        <p className="text-xs text-ink-muted">
          {t("assistants.a2a.readingWorkflows")}
        </p>
      ) : exposures.length === 0 ? (
        <p className="text-xs text-ink-muted">
          {t("assistants.a2a.noWorkflow")}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table
            aria-label={t("assistants.a2a.workflowsOf", {
              project: project.name,
            })}
          >
            <thead>
              <tr>
                <th>{t("assistants.a2a.workflow")}</th>
                <th>{t("assistants.a2a.skill")}</th>
                <th>{t("assistants.a2a.takes")}</th>
                <th>{t("assistants.a2a.requiredFields")}</th>
              </tr>
            </thead>
            <tbody>
              {exposures.map((exposure) => (
                <WorkflowRow
                  key={exposure.workflow}
                  project={project.slug}
                  exposure={exposure}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p
        className="text-xs text-ink-muted"
        data-testid={`a2a-file-limit-${project.slug}`}
      >
        {t("assistants.a2a.fileLimit", {
          limit: formatMiB(a2aFileLimit(project.config)),
        })}{" "}
        <Link href={`/p/${project.slug}/settings/agents#a2a`}>
          {t("assistants.a2a.changeIt")}
        </Link>
      </p>
    </div>
  );
}

function WorkflowRow({
  project,
  exposure,
}: {
  project: string;
  exposure: Exposure;
}) {
  const { t } = useMessages();
  const yaml = `/p/${project}/workflows/${encodeURIComponent(exposure.workflow)}/yaml`;
  if (exposure.exposed) {
    const required = exposure.fields
      .filter((field) => field.required)
      .map((field) => field.name);
    return (
      <tr data-testid={`a2a-workflow-${exposure.workflow}`}>
        <td>{exposure.workflow}</td>
        <td>
          <Code>{exposure.skillId}</Code>
        </td>
        <td className="text-xs">{exposure.inputModes.join(", ")}</td>
        <td className="text-xs">
          {required.length > 0 ? required.join(", ") : t("assistants.a2a.none")}
        </td>
      </tr>
    );
  }
  return (
    <tr data-testid={`a2a-workflow-${exposure.workflow}`}>
      <td>{exposure.workflow}</td>
      <td colSpan={3} className="text-xs">
        <details>
          <summary className="cursor-pointer text-ink-muted">
            {t("assistants.a2a.notServed")}
          </summary>
          <div className="mt-2 space-y-2">
            <Extrait
              code={a2aBlock(exposure.workflow, exposure.description)}
              testId={`a2a-block-${exposure.workflow}`}
            />
            <Link href={yaml} data-testid={`a2a-yaml-${exposure.workflow}`}>
              {t("assistants.a2a.openYaml")}
            </Link>
          </div>
        </details>
      </td>
    </tr>
  );
}

/** The secondary way: a token that acts as you, 30 days, to try the door before an application does. */
function PersonalToken({
  project,
  onIssued,
}: {
  project: string | null;
  onIssued: (token: ApiTokenCreated) => void;
}) {
  const { t } = useMessages();
  const [issued, setIssued] = useState<ApiTokenCreated | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function issue() {
    setError(null);
    try {
      const token = await api.createToken({
        name: "A2A client",
        scopes: ["a2a"],
        project,
        expires_in_days: 30,
      });
      setIssued(token);
      onIssued(token);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.panel.tokenRefused"),
      );
    }
  }

  return (
    <div
      className="space-y-2 border-t border-line pt-3 text-sm"
      data-testid="a2a-personal"
    >
      <p className="text-ink-muted">
        {rich(t("assistants.a2a.personal"), {
          lead: (
            <strong className="text-ink">
              {t("assistants.a2a.tryYourself")}
            </strong>
          ),
          scope: <Code>a2a</Code>,
          bound: project
            ? rich(t("assistants.a2a.boundTo"), {
                project: <Code>{project}</Code>,
              })
            : null,
        })}
      </p>
      {error && <ErrorNote>{error}</ErrorNote>}
      {issued ? (
        <p className="break-all">
          {rich(t("assistants.a2a.tokenOnce"), {
            token: <Code data-testid="a2a-token">{issued.token}</Code>,
          })}
        </p>
      ) : (
        <Button onClick={() => void issue()}>
          {t("assistants.a2a.createToken")}
        </Button>
      )}
      <p className="text-xs text-ink-muted">
        {rich(t("assistants.a2a.or"), {
          command: <Code>{personalTokenCommand(project)}</Code>,
        })}
      </p>
    </div>
  );
}

/** The three ways to call, in tabs: the CLI, curl in A2A 0.3.0, A2A 1.0. */
function SnippetTabs({
  origin,
  org,
  skill,
  token,
}: {
  origin: string;
  org: string;
  skill: Served | null;
  token: string | null;
}) {
  const { t } = useMessages();
  const snippets = a2aSnippets({ origin, org, skill, token });
  const [active, setActive] = useState<SnippetId>("cli");
  const shown =
    snippets.find((snippet) => snippet.id === active) ?? snippets[0]!;
  return (
    <div className="space-y-2">
      <div
        role="tablist"
        aria-label={t("assistants.a2a.ways")}
        className="flex gap-6 overflow-x-auto border-b border-line pb-px"
      >
        {snippets.map((snippet) => (
          <button
            key={snippet.id}
            type="button"
            role="tab"
            aria-selected={snippet.id === shown.id}
            aria-controls="a2a-snippet-panel"
            onClick={() => setActive(snippet.id)}
            className={tabClasses(snippet.id === shown.id)}
          >
            {snippet.label}
          </button>
        ))}
      </div>
      <div
        id="a2a-snippet-panel"
        role="tabpanel"
        aria-label={shown.label}
        className="space-y-2"
      >
        <p className="text-xs text-ink-muted">
          {t("assistants.panel.pasteInto", { where: shown.where })}
        </p>
        <Extrait code={shown.code} testId="a2a-snippet" />
      </div>
    </div>
  );
}

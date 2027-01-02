// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { ConnectorIcon } from "@/components/connector-icon";
import {
  githubRepoOf,
  hasInstallationOn,
  InstallOnGitHub,
  ownerOf,
  useGitHubStatus,
} from "@/components/github-repo-field";
import {
  ConnectorForm,
  type ConnectorBody,
} from "@/components/project-settings/connector-form";
import type { SecretDraft } from "@/components/secret-field";
import { Badge, Button, Drawer } from "@/components/ui";
import { WritesAs } from "@/components/who-writes";
import { connectorState } from "@/lib/connector-state";
import { useRepositoryAccess } from "@/components/project-settings/repository-access";
import {
  coveredRepositories,
  repositoryFromProject,
  usedConfig,
  type ProjectConfigLike,
} from "@/lib/connector-repository";
import type { JsonSchema } from "@/components/schema-form";
import { kindTitle } from "@/lib/connector-kinds";
import type {
  ConnectorDto,
  ConnectorType,
  ProjectRequirement,
} from "@/lib/types";
import { rich } from "@/components/project/rich";
import { useMessages } from "@/lib/i18n";

/** The config keys that say WHERE a connector points, in the order a person would look for them. */
const CONFIG_KEYS = [
  "repo",
  "owner",
  "gitops_repo",
  "project_key",
  "base_url",
  "url",
  "channel",
  "namespace",
];

/** A one-line reading of the configuration: `owner/repo`, a GitOps repository, a base URL. */
export function configurationEnClair(
  config: Record<string, unknown> | undefined,
): string {
  for (const key of CONFIG_KEYS) {
    const value = config?.[key];
    if (typeof value === "string" && value) return value;
  }
  return "";
}

/**
 * Which workflows need a capability. A reason reads `<workflow>: <why>`; the card names the workflows
 * and keeps the full sentences behind a disclosure.
 */
export function workflowsQuiExigent(reasons: string[]): string[] {
  const names = reasons
    .map((reason) => /^([\w.-]+): /.exec(reason)?.[1])
    .filter((name): name is string => !!name);
  return [...new Set(names)];
}

/**
 * The GitHub subtitle of a card: which account's installation the connector goes through, or the way to
 * install the App when its repository's owner has none (ADR 0073). Never an installation id.
 */
function GitHubVia({ repo }: { repo: string }) {
  const status = useGitHubStatus();
  const { t } = useMessages();
  const owner = ownerOf(repo);
  if (!status.data?.configured || !owner) return null;
  const installation = status.data.installations.find(
    (i) => i.claimed && !i.suspended && i.account_login.toLowerCase() === owner,
  );
  if (installation) {
    return (
      <p className="text-xs text-ink-muted" data-testid="github-via">
        {t("project.connectorCard.via", {
          account: installation.account_login,
        })}
      </p>
    );
  }
  if (hasInstallationOn(status.data, owner)) return null;
  return (
    <div
      className="flex flex-wrap items-center gap-2 text-xs text-warn"
      data-testid="github-via"
    >
      <span>{t("project.connectorCard.notInstalled", { owner })}</span>
      <InstallOnGitHub />
    </div>
  );
}

/** Above this many repositories the card shows the first ones and folds the rest behind "and N more". */
const SHOWN = 3;

/**
 * Every repository the connector covers, the primary first and marked, each with what the App does with it.
 * Above `SHOWN`, the ones with a problem come first, so that none is hidden behind the fold.
 */
function CoveredRepositories({
  repositories,
  github,
}: {
  repositories: string[];
  github: boolean;
}) {
  const { t } = useMessages();
  const [all, setAll] = useState(false);
  const access = useRepositoryAccess(github ? repositories : []);
  const primary = repositories[0] as string;
  const problem = (name: string) => {
    const state = access(name);
    return state === "hidden" || state === "notInstalled";
  };
  const ordered =
    repositories.length > SHOWN
      ? [
          ...repositories.filter(problem),
          ...repositories.filter((name) => !problem(name)),
        ]
      : repositories;
  const shown = all ? ordered : ordered.slice(0, SHOWN);
  const more = ordered.length - shown.length;
  const attention = repositories.filter(problem).length;
  return (
    <div className="space-y-1" data-testid="covered-repositories-block">
      <ul
        aria-label={t("project.connectorCard.repositories")}
        className="space-y-1"
        data-testid="covered-repositories"
      >
        {shown.map((name) => {
          const state = access(name);
          return (
            <li
              key={name.toLowerCase()}
              className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-ink-muted"
            >
              <span className="font-mono break-all">{name}</span>
              {name === primary && (
                <Badge tone="neutral" dot={false}>
                  {t("project.connectorCard.primary")}
                </Badge>
              )}
              {state === "visible" && (
                <span className="text-ok">
                  {t("project.connectorForm.repoVisible")}
                </span>
              )}
              {state === "hidden" && (
                <span className="text-warn">
                  {t("project.connectorForm.repoHidden")}
                </span>
              )}
              {state === "notInstalled" && (
                <span className="flex flex-wrap items-center gap-2 text-warn">
                  {t("partsA.githubRepo.notInstalledOn", {
                    owner: ownerOf(name),
                  })}
                  <InstallOnGitHub />
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {(more > 0 || all) && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <button
            type="button"
            className="underline"
            aria-expanded={all}
            onClick={() => setAll(!all)}
          >
            {all
              ? t("project.connectorCard.showFewer")
              : t("project.connectorCard.andMore", { count: more })}
          </button>
          {!all && attention > 0 && (
            <span className="text-warn">
              {t("project.connectorCard.needAttention", { count: attention })}
            </span>
          )}
        </div>
      )}
      {github && access(primary) !== "notInstalled" && (
        <GitHubVia repo={primary} />
      )}
    </div>
  );
}

export function ConnectorCard({
  kind,
  exigence,
  actuel,
  types,
  project,
  onSave,
  onSecret,
  onClearSecret,
  onTest,
}: {
  kind: string;
  exigence?: ProjectRequirement;
  actuel?: ConnectorDto;
  types: ConnectorType[];
  project?: { id?: string; slug?: string; config: ProjectConfigLike };
  onSave: (body: ConnectorBody) => Promise<void>;
  onSecret: (field: string, draft: SecretDraft) => Promise<void>;
  onClearSecret: (field: string) => Promise<void>;
  onTest: () => Promise<void>;
}) {
  const { t } = useMessages();
  const [ouvert, setOuvert] = useState(false);
  const state = connectorState({
    connector: actuel,
    requirement: exigence,
    required: exigence !== undefined,
  });
  const shownType = actuel?.type ?? exigence?.default_type ?? undefined;
  const typeName = shownType
    ? (types.find((candidate) => candidate.type === shownType)?.display ??
      shownType)
    : undefined;
  // As the connector uses it: the repository it does not name is the project's (ADR 0298).
  const config = actuel
    ? usedConfig(
        types.find((candidate) => candidate.type === actuel.type),
        actuel.config,
        project?.config,
      )
    : undefined;
  const covered = actuel
    ? coveredRepositories(
        repositoryFromProject(
          types.find((candidate) => candidate.type === actuel.type)
            ?.config_schema as JsonSchema | undefined,
          project?.config,
        ),
        actuel.config,
      )
    : [];
  const several = covered.length > 1;
  const reglage = configurationEnClair(config);
  const raisons = exigence?.reasons ?? [];
  const workflows = workflowsQuiExigent(raisons);
  const title = kindTitle(kind);
  return (
    <li
      className="flex flex-col gap-3 rounded-md border border-line bg-surface p-4"
      data-testid={`connector-kind-${kind}`}
    >
      <div className="flex items-start gap-3">
        <span
          role="img"
          aria-label={typeName ?? title}
          className="grid size-10 shrink-0 place-items-center rounded-md border border-line bg-surface-sunken text-ink"
        >
          <ConnectorIcon kind={kind} type={shownType ?? ""} size={22} />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold text-ink">
            {title}{" "}
            <code className="ml-1 text-xs font-normal text-ink-muted">
              {kind}
            </code>
          </h3>
          {typeName && (
            <p className="text-xs break-words text-ink-muted" data-verbatim>
              {typeName}
            </p>
          )}
          {several && actuel && (
            <CoveredRepositories
              repositories={covered}
              github={githubRepoOf(actuel.type, config) !== null}
            />
          )}
          {!several && reglage && (
            <p className="font-mono text-xs break-all text-ink-muted">
              {reglage}
            </p>
          )}
          {!several && actuel && githubRepoOf(actuel.type, config) && (
            <GitHubVia repo={githubRepoOf(actuel.type, config) as string} />
          )}
          {/* Who the bookkeeping's writes act as (ADR 0107 point 4). */}
          {actuel && kind === "tracker" && (
            <WritesAs type={actuel.type} config={actuel.config} />
          )}
        </div>
      </div>
      {state && (
        <div>
          <Badge tone={state.tone} data-testid={`state-${kind}`}>
            {state.label}
          </Badge>
        </div>
      )}
      {state &&
        (state.standIn || (state.detail && state.action !== "connect")) && (
          <p className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
            {state.standIn && (
              <Badge tone="warn" dot={false}>
                {t("project.connectorCard.standIn")}
              </Badge>
            )}
            {state.detail &&
              state.action !== "connect" &&
              state.label !== "Provided by the platform" && (
                <span>{state.detail}</span>
              )}
          </p>
        )}
      {workflows.length > 0 && (
        <p className="text-xs text-ink-muted">
          {rich(t("project.connectorCard.neededBy"), {
            workflows: <span className="text-ink">{workflows.join(", ")}</span>,
          })}
        </p>
      )}
      {raisons.length > 0 && (
        <details className="text-xs text-ink-muted">
          <summary className="cursor-pointer">
            {t("project.connectorCard.why")}
          </summary>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {raisons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </details>
      )}
      <div className="mt-auto flex flex-wrap justify-end gap-2">
        {actuel && (
          <Button size="sm" onClick={() => void onTest()}>
            {t("project.connectorCard.test")}
          </Button>
        )}
        <Button size="sm" onClick={() => setOuvert(true)}>
          {actuel
            ? t("project.connectorCard.edit")
            : t("project.connectorCard.configure")}
        </Button>
      </div>
      <Drawer
        open={ouvert}
        onClose={() => setOuvert(false)}
        title={`${title}${typeName ? ` · ${typeName}` : ""}`}
      >
        {/* Mounted while the drawer is open only: the native dialog keeps its children in the page,
            and the form's setup procedure (S39-23) opens when the form is shown, not at page load. */}
        {ouvert && (
          <ConnectorForm
            types={types}
            actuel={actuel}
            project={project}
            onSecret={onSecret}
            onClearSecret={onClearSecret}
            onSave={async (body) => {
              await onSave(body);
              setOuvert(false);
            }}
          />
        )}
      </Drawer>
    </li>
  );
}

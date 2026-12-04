// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type ReactNode } from "react";
import {
  CatalogueCard,
  CatalogueGrid,
} from "@/components/catalogue/catalogue-grid";
import { CataloguePurpose } from "@/components/catalogue/catalogue-purpose";
import { EnablementDrawer } from "@/components/catalogue/enablement-drawer";
import { CatalogueFacets } from "@/components/catalogue/facets";
import { ProjectConnectorDrawer } from "@/components/catalogue/project-connector-drawer";
import { ConnectorIcon } from "@/components/connector-icon";
import { settingsHref } from "@/components/project-settings/groups";
import { Badge, Button, ReadState } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import {
  NO_FILTERS,
  projectsLabel,
  type CatalogueFilters,
} from "@/lib/catalogue";
import { cn } from "@/lib/cn";
import { filterConnectorEntries } from "@/lib/connector-catalogue";
import { someOf } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { ConnectorCatalogueEntry, ConnectorEnablement } from "@/lib/types";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { rich } from "@/components/assistants/rich";

const TOGGLES: { key: string; label: MessageKey }[] = [
  { key: "organisation", label: "assistants.connectors.toggleOrg" },
  { key: "project", label: "assistants.connectors.toggleProject" },
];

const SCOPE_HINT = {
  project: "assistants.connectors.hintProject",
  organisation: "assistants.connectors.hintOrg",
} as const;

type View = "cards" | "list";

/** What a card or a row may open: the enablement of an installed connector, or a type's projects. */
type Opened =
  | { enablement: ConnectorEnablement; projects: string[] }
  | { entry: ConnectorCatalogueEntry };

/** The families in the order the server sent them, each once. */
function familiesOf(entries: ConnectorCatalogueEntry[]): string[] {
  return [...new Set(entries.map((entry) => entry.family))];
}

/**
 * The connectors the platform can reach (ADR 0074), by family. An organisation connector is installed
 * once by the administrator and enabled per project; a project connector is configured in the
 * project's settings. What the caller may do comes from the server (`can`, `cannot_reason`), never
 * from a role guessed here.
 *
 * Nothing on a card or a row grows with the number of projects: at most two controls (the project the
 * page was opened for, `?project=<slug>`, and a panel for the others) and names cut to a few. The
 * page shows cards, or a dense list (`?view=list`).
 */
export default function ConnectorCataloguePage() {
  return (
    <Suspense>
      <ConnectorCatalogue />
    </Suspense>
  );
}

function ConnectorCatalogue() {
  const { t } = useMessages();
  const { org } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const view: View = params.get("view") === "list" ? "list" : "cards";
  const project = params.get("project") || null;
  const catalogue = useQuery({
    queryKey: ["connector-catalogue", org],
    queryFn: () => api.connectorCatalogue(org),
  });
  const [filters, setFilters] = useState<CatalogueFilters>(NO_FILTERS);
  const [opened, setOpened] = useState<Opened | null>(null);
  const entries = catalogue.data?.entries ?? [];
  const shown = filterConnectorEntries(entries, filters);

  function go(next: { view?: View; project?: string | null }) {
    const query = new URLSearchParams(params.toString());
    const v = next.view ?? view;
    const p = next.project === undefined ? project : next.project;
    if (v === "list") query.set("view", "list");
    else query.delete("view");
    if (p) query.set("project", p);
    else query.delete("project");
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname);
  }

  const open = {
    enablement: (enablement: ConnectorEnablement, projects: string[]) =>
      setOpened({ enablement, projects }),
    projects: (entry: ConnectorCatalogueEntry) => setOpened({ entry }),
  };

  return (
    <div className="space-y-5">
      <OrgPageHeader title={t("assistants.connectors.title")} />
      <p className="max-w-3xl text-sm text-ink-muted">
        {rich(t("assistants.connectors.intro"), {
          organisation: (
            <strong className="font-medium text-ink">
              {t("assistants.connectors.organisation")}
            </strong>
          ),
          project: (
            <strong className="font-medium text-ink">
              {t("assistants.connectors.project")}
            </strong>
          ),
          library: (
            <Link href="/connectors/mcp-servers" className="underline">
              {t("assistants.connectors.ownLibrary")}
            </Link>
          ),
        })}
      </p>
      <CataloguePurpose kind="connectors" />
      {project && (
        <p
          className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm"
          role="status"
          data-testid="project-context"
        >
          <span>
            {rich(t("assistants.connectors.configuringFor"), {
              project: <strong data-verbatim>{project}</strong>,
            })}
          </span>
          <button
            type="button"
            className="text-ink-muted underline pointer-coarse:min-h-11"
            onClick={() => go({ project: null })}
          >
            {t("assistants.connectors.showEvery")}
          </button>
        </p>
      )}
      <ReadState lecture={catalogue} quoi={t("assistants.library.reading")} />
      {catalogue.data && (
        <>
          <div className="flex flex-wrap items-end gap-3">
            <div className="min-w-0 flex-1">
              <CatalogueFacets
                filters={filters}
                onChange={setFilters}
                categories={familiesOf(entries)}
                toggles={TOGGLES.map((toggle) => ({
                  key: toggle.key,
                  label: t(toggle.label),
                }))}
                shown={shown.length}
                total={entries.length}
                noun={t("assistants.connectors.noun")}
              />
            </div>
            <span
              className="inline-flex overflow-hidden rounded border border-line-strong text-xs"
              role="group"
              aria-label={t("assistants.connectors.view")}
            >
              {(["cards", "list"] as const).map((v) => (
                <button
                  key={v}
                  type="button"
                  aria-pressed={view === v}
                  className={cn(
                    "px-2.5 py-1 pointer-coarse:min-h-11",
                    view === v
                      ? "bg-surface-sunken text-ink"
                      : "text-ink-muted hover:text-ink",
                  )}
                  onClick={() => go({ view: v })}
                >
                  {v === "list"
                    ? t("assistants.connectors.list")
                    : t("assistants.connectors.cards")}
                </button>
              ))}
            </span>
          </div>
          {shown.length === 0 ? (
            <CatalogueGrid
              items={shown}
              keyOf={(e) => e.type}
              empty={t("assistants.library.loosen")}
              render={() => null}
            />
          ) : (
            familiesOf(shown).map((family) => {
              const inFamily = shown.filter((entry) => entry.family === family);
              return (
                <section
                  key={family}
                  aria-labelledby={`family-${family}`}
                  className="space-y-3"
                  data-testid={`family-${family}`}
                >
                  <h2
                    id={`family-${family}`}
                    className="text-base font-semibold"
                  >
                    {family}
                  </h2>
                  {view === "list" ? (
                    <EntryTable
                      family={family}
                      entries={inFamily}
                      project={project}
                      open={open}
                    />
                  ) : (
                    <CatalogueGrid
                      items={inFamily}
                      keyOf={(entry) => `${entry.kind}/${entry.type}`}
                      empty=""
                      render={(entry) => (
                        <Entry entry={entry} project={project} open={open} />
                      )}
                    />
                  )}
                </section>
              );
            })
          )}
        </>
      )}
      {opened && "enablement" in opened && (
        <EnablementDrawer
          org={org}
          enablement={opened.enablement}
          projects={opened.projects}
          onClose={() => setOpened(null)}
        />
      )}
      {opened && "entry" in opened && (
        <ProjectConnectorDrawer
          entry={opened.entry}
          onClose={() => setOpened(null)}
        />
      )}
    </div>
  );
}

type Openers = {
  enablement: (enablement: ConnectorEnablement, projects: string[]) => void;
  projects: (entry: ConnectorCatalogueEntry) => void;
};

function where(item: ConnectorEnablement, t: Translate): string {
  if (item.availability === "all_projects")
    return t("assistants.library.onEvery");
  if (item.enabled_projects.length === 0) return t("assistants.library.onNone");
  return t("assistants.library.onIn", {
    projects: someOf(item.enabled_projects),
  });
}

/** Where a type is in use, one short line each: configured in projects, or installed and turned on. */
function usage(
  entry: ConnectorCatalogueEntry,
  t: Translate,
): { key: string; text: ReactNode }[] {
  const lines: { key: string; text: ReactNode }[] = [];
  if (entry.configured_in.length > 0)
    lines.push({
      key: "configured",
      text: t("assistants.connectors.configuredIn", {
        projects: someOf(entry.configured_in),
      }),
    });
  for (const item of entry.enablement) {
    lines.push({
      key: `enablement-${item.connector}`,
      text: rich(
        t("assistants.library.installedAs", { where: where(item, t) }),
        {
          connector: <strong data-verbatim>{item.connector}</strong>,
        },
      ),
    });
  }
  return lines;
}

const LINK =
  "inline-flex items-center rounded border border-line px-2 py-1 text-sm underline pointer-coarse:min-h-11";

/**
 * What the caller may do with a type, as the server decided. A project connector offers at most two
 * controls whatever the number of projects: the project the page was opened for, and a panel for the
 * others (or a single link when there is only one project to configure in).
 */
function Actions({
  entry,
  project,
  open,
}: {
  entry: ConnectorCatalogueEntry;
  project: string | null;
  open: Openers;
}) {
  const { t } = useMessages();
  const projectScope = entry.scope === "project";
  const selected = entry.enablement.filter(
    (item) => item.availability === "selected_projects",
  );
  const canDeclare = !projectScope && entry.can.install;
  const configurable = projectScope ? entry.can.configure_projects : [];
  const here = project && configurable.includes(project) ? project : null;
  const only = configurable.length === 1 ? configurable[0]! : null;
  const direct = here ?? only;
  const panel =
    configurable.length > 1 ||
    (configurable.length > 0 &&
      entry.configured_in.some((slug) => slug !== direct));
  const canEnable = entry.can.enable_projects.length > 0 && selected.length > 0;
  return (
    <>
      <div
        className="flex flex-wrap gap-2"
        data-testid={`actions-${entry.kind}-${entry.type}`}
      >
        {canDeclare && (
          <Link
            href={`/connectors/installed/new?type=${entry.kind}/${entry.type}`}
            className={LINK}
          >
            {t("assistants.connectors.declare")}
          </Link>
        )}
        {direct && (
          <Link href={settingsHref(direct, "connections")} className={LINK}>
            {rich(t("assistants.connectors.configureIn"), {
              project: <span data-verbatim>&nbsp;{direct}</span>,
            })}
          </Link>
        )}
        {panel && (
          <Button size="sm" onClick={() => open.projects(entry)}>
            {direct
              ? t("assistants.connectors.otherProjects")
              : t("assistants.connectors.configureEllipsis")}
          </Button>
        )}
        {canEnable &&
          selected.map((item) => (
            <Button
              key={item.connector}
              size="sm"
              onClick={() => open.enablement(item, entry.can.enable_projects)}
            >
              {projectsLabel(item.connector, selected.length)}
            </Button>
          ))}
      </div>
      {!canDeclare &&
        configurable.length === 0 &&
        !canEnable &&
        entry.cannot_reason && (
          <p className="text-xs text-ink-muted">{entry.cannot_reason}</p>
        )}
    </>
  );
}

function ScopeBadge({ entry }: { entry: ConnectorCatalogueEntry }) {
  const { t } = useMessages();
  const project = entry.scope === "project";
  return (
    <Badge
      tone={project ? "neutral" : "accent"}
      title={t(SCOPE_HINT[entry.scope])}
    >
      {project
        ? t("assistants.connectors.scopeProject")
        : t("assistants.connectors.scopeOrg")}
    </Badge>
  );
}

function Entry({
  entry,
  project,
  open,
}: {
  entry: ConnectorCatalogueEntry;
  project: string | null;
  open: Openers;
}) {
  const { t } = useMessages();
  return (
    <CatalogueCard
      id={`${entry.kind}-${entry.type}`}
      titleLevel="h3"
      icon={
        <ConnectorIcon
          kind={entry.kind}
          type={entry.type}
          className="shrink-0 text-ink-muted"
        />
      }
      title={entry.display}
      publisher={`${entry.kind}/${entry.type}`}
      badges={
        <>
          <ScopeBadge entry={entry} />
          {entry.installed_as.length > 0 && (
            <Badge tone="ok">{t("assistants.library.installed")}</Badge>
          )}
        </>
      }
      facts={
        <>
          {entry.capabilities.length > 0 && (
            <p>
              {t("assistants.connectors.capabilities", {
                list: entry.capabilities.join(", "),
              })}
            </p>
          )}
          {entry.operations > 0 && (
            <p>
              {t("assistants.connectors.operations", {
                count: entry.operations,
              })}
            </p>
          )}
          {entry.secret_fields.length > 0 && (
            <p>
              {t(
                entry.secret_fields.length === 1
                  ? "assistants.connectors.needsOne"
                  : "assistants.connectors.needsMany",
                {
                  count: entry.secret_fields.length,
                },
              )}
            </p>
          )}
          {usage(entry, t).map((line) => (
            <p
              key={line.key}
              data-testid={line.key === "configured" ? undefined : line.key}
            >
              {line.text}
            </p>
          ))}
        </>
      }
      footer={<Actions entry={entry} project={project} open={open} />}
    />
  );
}

/** The dense view: one row per type, the same facts and the same actions as a card. */
function EntryTable({
  family,
  entries,
  project,
  open,
}: {
  family: string;
  entries: ConnectorCatalogueEntry[];
  project: string | null;
  open: Openers;
}) {
  const { t } = useMessages();
  return (
    <div className="overflow-x-auto rounded-md border border-line">
      <table
        className="w-full min-w-[44rem] table-fixed text-left text-sm"
        aria-labelledby={`family-${family}`}
      >
        <thead className="bg-surface-sunken text-xs text-ink-muted">
          <tr>
            <th scope="col" className="w-[32%] px-3 py-2 font-medium">
              {t("assistants.connectors.connector")}
            </th>
            <th scope="col" className="w-32 px-3 py-2 font-medium">
              {t("assistants.connectors.scope")}
            </th>
            <th scope="col" className="px-3 py-2 font-medium">
              {t("assistants.connectors.inUse")}
            </th>
            <th scope="col" className="w-[30%] px-3 py-2 font-medium">
              <span className="sr-only">
                {t("assistants.connectors.actions")}
              </span>
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {entries.map((entry) => {
            const lines = usage(entry, t);
            return (
              <tr
                key={`${entry.kind}/${entry.type}`}
                data-testid={`row-${entry.kind}-${entry.type}`}
                className="align-top"
              >
                <th scope="row" className="px-3 py-2 font-normal">
                  <span
                    className="flex items-center gap-2 font-medium text-ink"
                    data-verbatim
                  >
                    <ConnectorIcon
                      kind={entry.kind}
                      type={entry.type}
                      className="shrink-0 text-ink-muted"
                    />
                    {entry.display}
                  </span>
                  <span className="block text-xs text-ink-muted" data-verbatim>
                    {entry.kind}/{entry.type}
                    {entry.secret_fields.length > 0 &&
                      t(
                        entry.secret_fields.length === 1
                          ? "assistants.connectors.secretsOne"
                          : "assistants.connectors.secretsMany",
                        {
                          count: entry.secret_fields.length,
                        },
                      )}
                  </span>
                </th>
                <td className="px-3 py-2">
                  <ScopeBadge entry={entry} />
                </td>
                <td className="px-3 py-2 text-xs text-ink-muted">
                  {lines.length === 0
                    ? "—"
                    : lines.map((line) => <p key={line.key}>{line.text}</p>)}
                </td>
                <td className="px-3 py-2">
                  <Actions entry={entry} project={project} open={open} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { api } from "@/lib/api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import { useSession } from "@/lib/session";
import { eur, percent, relative, shortDate } from "@/lib/format";
import { Empty, ErrorNote, Stat, ProjectBadge } from "@/components/ui";
import { ConfidentialName } from "@/components/project/confidential-badge";
import { OrgPageHeader } from "@/components/org-page-header";
import { Activity, FolderKanban, Wallet } from "lucide-react";
import { cn } from "@/lib/cn";
import { HUE_CLASSES, hueOf } from "@/lib/workflow-hue";
import { acceptanceRate } from "@/lib/neutral-names";
import { useMessages } from "@/lib/i18n";
import type { ProjectDto } from "@/lib/types";

/**
 * The projects of the organisation. Ask is the home (`/`); this list lives at `/projects`. Its figures
 * stay on top; the list is the console's table (rule A, ADR 0265): search, sortable columns, pages, a row
 * opening the project, ticks with Suspend and Archive (each confirmed, as in the project's danger zone),
 * and New project opening `/projects/new`. An archived project is left out unless "Show archived" is ticked: the
 * Archive confirmation promises it leaves the project lists, and the figures on top count what the table shows.
 */
export default function ProjectsPage() {
  const { org, orgs } = useSession();
  const mine = orgs.find((o) => o.slug === org);
  // The API decides (ADR 0382); a button that would only be refused is not shown.
  const mayCreate =
    mine?.role === "org_admin" ||
    (mine?.project_creation === "members" && Boolean(mine.role));
  const { t } = useMessages();
  const client = useQueryClient();
  // Every page (ADR 0265 §6): the table searches, sorts and pages what it holds.
  const { data, isLoading, error } = useQuery({
    queryKey: ["projects", org, "all"],
    queryFn: () => api.allProjects(org),
  });
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const archived = (data ?? []).filter((p) => p.status === "archived").length;
  const projects = (data ?? []).filter(
    (p) => showArchived || p.status !== "archived",
  );
  const actifs = projects.reduce(
    (n, p) => n + (p.stats?.active_work_items ?? 0),
    0,
  );
  const cost = projects.reduce((n, p) => n + (p.stats?.cost_month_eur ?? 0), 0);

  async function settle(result: BulkOutcome) {
    setOutcome(result);
    await client.invalidateQueries({ queryKey: ["projects", org] });
  }
  const names = (rows: ProjectDto[]) => rows.map((p) => p.slug).join(", ");
  const bulkActions: BulkAction<ProjectDto>[] = [
    {
      key: "suspend",
      label: t("project.danger.suspend"),
      confirm: (rows) =>
        t("shell.home.suspendQuestion", { n: rows.length, names: names(rows) }),
      run: async (rows) =>
        settle(await onEach(rows, (p) => p.slug, (p) => api.suspendProject(p.slug))),
      // The danger zone offers it to an active project only.
      disabled: (rows) => rows.some((p) => p.status !== "active"),
    },
    {
      key: "archive",
      label: t("project.danger.archive"),
      tone: "danger",
      confirm: (rows) =>
        t("shell.home.archiveQuestion", { n: rows.length, names: names(rows) }),
      run: async (rows) =>
        settle(await onEach(rows, (p) => p.slug, (p) => api.deleteProject(p.slug))),
      disabled: (rows) => rows.some((p) => p.status === "archived"),
    },
    {
      // ADR 0313: archived projects only, a word typed out; each answer is the project's own (`onEach`).
      key: "erase",
      label: t("project.danger.erase"),
      tone: "danger",
      confirm: (rows) =>
        t("shell.home.eraseQuestion", { n: rows.length, names: names(rows) }),
      reason: {
        label: t("shell.home.eraseType", { word: t("shell.home.eraseWord") }),
        required: true,
        accepts: (typed) =>
          typed.trim().toLowerCase() === t("shell.home.eraseWord"),
      },
      run: async (rows) =>
        settle(
          await onEach(rows, (p) => p.slug, (p) => api.eraseProject(p.slug, p.slug)),
        ),
      disabled: (rows) => rows.some((p) => p.status !== "archived"),
    },
  ];

  const columns: DataColumn<ProjectDto>[] = [
    {
      key: "name",
      header: t("shell.home.project"),
      cell: (project) => (
        <span className="flex items-center gap-2.5">
          <ProjectAvatar name={project.name} slug={project.slug} />
          <span className="flex flex-col">
            <ConfidentialName
              name={project.name}
              confidential={project.confidential === true}
            />
            <span className="font-mono text-xs font-normal text-ink-muted">
              {project.slug}
            </span>
          </span>
        </span>
      ),
      sortValue: (project) => project.name,
    },
    {
      key: "status",
      header: t("shell.home.status"),
      cell: (project) => (
        <ProjectBadge status={project.status} />
      ),
      sortValue: (project) => project.status,
    },
    {
      key: "workflow",
      header: t("shell.common.workflow"),
      className: "text-xs",
      cell: (project) => (
        <span className="flex flex-col">
          <span data-verbatim>{project.workflow_name ?? "—"}</span>
          <span className="text-ink-muted">{project.policy_name ?? "—"}</span>
        </span>
      ),
      sortValue: (project) => project.workflow_name,
    },
    {
      key: "active",
      header: t("shell.home.activeTickets"),
      align: "right",
      cell: (project) => (
        <span className="font-mono">{project.stats?.active_work_items ?? 0}</span>
      ),
      sortValue: (project) => project.stats?.active_work_items ?? 0,
    },
    {
      key: "cost",
      header: t("shell.home.costThisMonth"),
      align: "right",
      cell: (project) => (
        <span className="flex flex-col items-end">
          <span className="font-mono">{eur(project.stats?.cost_month_eur)}</span>
          {project.stats?.budget_month_eur ? (
            <span className="text-xs text-ink-muted">
              {t("shell.home.ofBudget", {
                budget: eur(project.stats.budget_month_eur),
              })}
            </span>
          ) : null}
        </span>
      ),
      sortValue: (project) => project.stats?.cost_month_eur ?? 0,
    },
    {
      key: "firstPass",
      header: t("shell.home.prsFirstPass"),
      align: "right",
      cell: (project) => (
        <span className="font-mono">{percent(acceptanceRate(project.stats))}</span>
      ),
      sortValue: (project) => acceptanceRate(project.stats),
    },
    {
      key: "updated",
      header: t("shell.home.updated"),
      cell: (project) => (
        <span
          className="text-xs"
          title={project.updated_at ? shortDate(project.updated_at) : undefined}
        >
          {project.updated_at ? relative(project.updated_at) : "—"}
        </span>
      ),
      sortValue: (project) => project.updated_at,
    },
    {
      key: "created",
      header: t("shell.home.created"),
      cell: (project) => (
        <span className="text-xs">
          {project.created_at ? shortDate(project.created_at) : "—"}
        </span>
      ),
      sortValue: (project) => project.created_at,
    },
  ];

  return (
    <div className="space-y-8">
      <OrgPageHeader
        title={t("shell.home.title")}
        eyebrow={t("shell.home.eyebrow", { org })}
        description={t("shell.home.description")}
      />

      {error && <ErrorNote>{(error as Error).message}</ErrorNote>}
      {isLoading && <Empty>{t("shell.home.loading")}</Empty>}

      {projects.length > 0 && (
        <div className="grid grid-cols-2 border border-line md:grid-cols-3">
          <div className="p-6">
            <Stat
              value={projects.length}
              label={t("shell.home.title")}
              icon={FolderKanban}
              hue={1}
            />
          </div>
          <div className="border-l border-line p-6">
            <Stat
              value={actifs}
              label={t("shell.home.ticketsInFlight")}
              tone={actifs > 0 ? "accent" : "ink"}
              icon={Activity}
              hue={5}
            />
          </div>
          <div className="col-span-2 border-t border-line p-6 md:col-span-1 md:border-t-0 md:border-l">
            <Stat
              value={eur(cost)}
              label={t("shell.home.spentThisMonth")}
              icon={Wallet}
              hue={7}
            />
          </div>
        </div>
      )}

      {outcome && <BulkOutcomeNote outcome={outcome} testId="projects-bulk-outcome" />}
      {data && (
        <DataTable
          rows={projects}
          columns={columns}
          rowKey={(project) => project.slug}
          searchText={(project) =>
            [
              project.slug,
              project.name,
              project.status,
              project.workflow_name ?? "",
              project.policy_name ?? "",
            ].join(" ")
          }
          searchPlaceholder={t("shell.home.search")}
          rowHref={(project) => `/p/${encodeURIComponent(project.slug)}`}
          bulkActions={bulkActions}
          createHref={mayCreate ? "/projects/new" : undefined}
          createLabel={t("shell.home.newProject")}
          caption={t("shell.home.title")}
          testId="projects"
          rowTestId={(project) => `project-${project.slug}`}
          initialSort={{ key: "name", direction: "asc" }}
          toolbar={
            archived > 0 && (
              <label className="flex items-center gap-2 text-sm text-ink-muted">
                <input
                  type="checkbox"
                  checked={showArchived}
                  onChange={(event) => setShowArchived(event.target.checked)}
                  data-testid="projects-show-archived"
                />
                {t("shell.home.showArchived", { n: archived })}
              </label>
            )
          }
          empty={
            <>
              <strong className="block">{t("shell.home.noProject")}</strong>
              {mayCreate ? (
                <>
                  {t("shell.home.emptyBody")}{" "}
                  <Link href="/projects/new" className="underline">
                    {t("shell.home.createFirst")}
                  </Link>
                </>
              ) : (
                t("shell.home.askForAProject")
              )}
            </>
          }
        />
      )}
    </div>
  );
}

/**
 * A project's mark (S55-10): its initial on the hue of its slug, the same on every visit — the list
 * read as a grid of identical grey cards. Decorative: the name is beside it.
 */
function ProjectAvatar({ name, slug }: { name: string; slug: string }) {
  const hue = HUE_CLASSES[hueOf(slug)];
  return (
    <span
      aria-hidden
      data-testid={`project-avatar-${slug}`}
      className={cn(
        "flex size-8 shrink-0 items-center justify-center rounded-md border text-sm font-semibold",
        hue.soft,
        hue.line,
        hue.ink,
      )}
    >
      {(name.trim()[0] ?? slug[0] ?? "?").toUpperCase()}
    </span>
  );
}

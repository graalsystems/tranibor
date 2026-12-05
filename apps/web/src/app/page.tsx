// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { api } from "@/lib/api";
import { hasReleaseTrain } from "@/lib/release-train";
import { useSession } from "@/lib/session";
import { eur, percent, relative } from "@/lib/format";
import {
  buttonClasses,
  Card,
  Empty,
  ErrorNote,
  Stat,
  StateBadge,
} from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { AskHome } from "@/components/ask/ask-home";
import { Activity, FolderKanban, Wallet } from "lucide-react";
import { cn } from "@/lib/cn";
import { HUE_CLASSES, hueOf } from "@/lib/workflow-hue";
import { acceptanceRate } from "@/lib/neutral-names";
import { useMessages } from "@/lib/i18n";

export default function ProjectsPage() {
  const { org, me } = useSession();
  const { t } = useMessages();
  const { data, isLoading, error } = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const projects = data?.items ?? [];
  const actifs = projects.reduce(
    (n, p) => n + (p.stats?.active_work_items ?? 0),
    0,
  );
  const cost = projects.reduce((n, p) => n + (p.stats?.cost_month_eur ?? 0), 0);

  return (
    <div className="space-y-12">
      {me && <AskHome me={me} org={org} />}
      <OrgPageHeader
        title={t("shell.home.title")}
        eyebrow={t("shell.home.eyebrow", { org })}
        description={t("shell.home.description")}
        actions={
          <Link href="/projects/new" className={buttonClasses("primary", "md")}>
            {t("shell.home.newProject")}
          </Link>
        }
      />

      {error && <ErrorNote>{(error as Error).message}</ErrorNote>}
      {isLoading && <Empty>{t("shell.home.loading")}</Empty>}
      {data && projects.length === 0 && (
        <Empty
          title={t("shell.home.noProject")}
          icon={FolderKanban}
          hue={1}
          action={
            <Link
              href="/projects/new"
              className={buttonClasses("primary", "sm")}
            >
              {t("shell.home.createFirst")}
            </Link>
          }
        >
          {t("shell.home.emptyBody")}
        </Empty>
      )}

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

      <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3">
        {projects.map((project) => (
          <Link
            key={project.id}
            href={`/p/${project.slug}`}
            className="group block no-underline"
          >
            <Card
              interactive
              className="h-full"
              eyebrow={project.slug}
              title={
                <span className="flex items-center gap-2.5">
                  <ProjectAvatar name={project.name} slug={project.slug} />
                  <h2 className="text-sm font-semibold text-ink" data-verbatim>
                    {project.name}
                  </h2>
                </span>
              }
              action={
                <StateBadge
                  state={project.status}
                  display={project.status}
                  kind={project.status === "active" ? "terminal" : "wait"}
                />
              }
            >
              {/* Not a <dl>: `Stat` renders neither <dt> nor <dd>, and axe rightly refuses it (definition-list). */}
              <div className="grid grid-cols-2 gap-x-6 gap-y-5 border-t border-line pt-5">
                <Stat
                  value={project.stats?.active_work_items ?? 0}
                  label={t("shell.home.activeTickets")}
                />
                <Stat
                  value={eur(project.stats?.cost_month_eur)}
                  label={
                    project.stats?.budget_month_eur
                      ? t("shell.home.ofBudget", {
                          budget: eur(project.stats.budget_month_eur),
                        })
                      : t("shell.home.costThisMonth")
                  }
                />
                <Stat
                  value={percent(acceptanceRate(project.stats))}
                  label={t("shell.home.prsFirstPass")}
                />
                {hasReleaseTrain(project) && (
                  <Stat
                    value={project.stats?.trains_pending ?? 0}
                    label={t("shell.home.trainsInFlight")}
                  />
                )}
              </div>
              <p className="mt-6 text-xs text-ink-muted">
                <span data-verbatim>{project.workflow_name ?? "—"}</span> ·{" "}
                {project.policy_name ?? "—"} · {relative(project.updated_at)}
              </p>
            </Card>
          </Link>
        ))}
      </div>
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

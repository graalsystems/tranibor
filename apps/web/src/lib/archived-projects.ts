// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { ProjectDto } from "@/lib/types";
import type { Recent } from "@/lib/recents";
import { useSession } from "@/lib/session";

/**
 * A project one may still pick: an archived one left the project lists (the Archive confirmation says so), so a
 * picker, a scope or a list of work to do does not offer it. Pages that only NAME a project keep every one.
 */
export function notArchived(project: Pick<ProjectDto, "status">): boolean {
  return project.status !== "archived";
}

/**
 * The visits minus the projects that were archived since: an archived project left the project lists (the Archive
 * confirmation says so), and the sidebar's Recent and the home's "Pick up" must not bring it back. It reads every
 * page of projects (the cache the projects table and the pickers share), and only when a project was visited; until
 * the list answers, or if it fails, the visits pass unchanged. A project the list no longer holds (deleted) goes too.
 */
export function useWithoutArchivedProjects<T extends Pick<Recent, "kind" | "href">>(items: T[]): T[] {
  const { org } = useSession();
  const anyProject = items.some((item) => item.kind === "project");
  const projects = useQuery({
    queryKey: ["projects", org, "all"],
    queryFn: () => api.allProjects(org),
    enabled: !!org && anyProject,
    retry: false,
  });
  if (!projects.data) return items;
  const live = new Set(projects.data.filter(notArchived).map((p) => `/p/${p.slug}`));
  return items.filter((item) => item.kind !== "project" || live.has(item.href));
}

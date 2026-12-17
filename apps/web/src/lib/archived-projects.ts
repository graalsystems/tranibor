// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Recent } from "@/lib/recents";
import { useSession } from "@/lib/session";

/**
 * The visits minus the projects that were archived since: an archived project left the project lists (the Archive
 * confirmation says so), and the sidebar's Recent and the home's "Pick up" must not bring it back. The list is the
 * one the status bar already reads (`["projects", org]`), so this asks the API nothing more; until it answers, or
 * if it fails, the visits pass unchanged. A project absent from it (beyond its first page) is kept: unknown is not
 * archived.
 */
export function useWithoutArchivedProjects<T extends Pick<Recent, "kind" | "href">>(items: T[]): T[] {
  const { org } = useSession();
  const anyProject = items.some((item) => item.kind === "project");
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
    enabled: !!org && anyProject,
    retry: false,
  });
  const archived = new Set(
    (projects.data?.items ?? [])
      .filter((p) => p.status === "archived")
      .map((p) => `/p/${p.slug}`),
  );
  if (archived.size === 0) return items;
  return items.filter((item) => item.kind !== "project" || !archived.has(item.href));
}

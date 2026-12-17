// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { notArchived } from "@/lib/archived-projects";
import type { ProjectDto } from "@/lib/types";

/**
 * Every project of the organisation the person may read, every page (ADR 0206): what a project picker offers.
 * One cache entry for the pickers and for the pages that check a chosen slug against the list.
 */
export function useAllProjects(org: string, enabled = true) {
  return useQuery({
    queryKey: ["projects", org, "all"],
    queryFn: () => api.allProjects(org),
    enabled: enabled && !!org,
    retry: false,
  });
}

const live = (rows: ProjectDto[]) => rows.filter(notArchived);

/**
 * The projects one may still choose (a picker, a scope, a target): every page, archived ones left out. Same cache
 * entry as `useAllProjects`; the filter runs per reader.
 */
export function useLiveProjects(org: string, enabled = true) {
  return useQuery({
    queryKey: ["projects", org, "all"],
    queryFn: () => api.allProjects(org),
    enabled: enabled && !!org,
    retry: false,
    select: live,
  });
}

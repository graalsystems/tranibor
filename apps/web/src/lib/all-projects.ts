// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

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

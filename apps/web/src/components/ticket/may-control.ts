// SPDX-License-Identifier: Apache-2.0
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { canControlItems } from "@/lib/memberships";

/** Whether the person may control the project's work items (`canControlItems`); false until it is read. */
export function useMayControlItems(slug: string, enabled = true): boolean {
  // The same reads as the session and the workflows page: one request each, shared through the cache.
  const me = useQuery({
    queryKey: ["me"],
    queryFn: () => api.me(),
    retry: false,
    enabled,
  });
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
    enabled,
  });
  return (
    !!me.data &&
    !!project.data &&
    canControlItems(
      me.data.memberships ?? [],
      project.data.org,
      project.data.slug,
    )
  );
}

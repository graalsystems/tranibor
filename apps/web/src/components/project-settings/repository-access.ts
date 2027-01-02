// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueries } from "@tanstack/react-query";
import {
  hasInstallationOn,
  ownerOf,
  useGitHubStatus,
} from "@/components/github-repo-field";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";

/**
 * What the Tranibor App can do with a repository: `notInstalled` when its owner has no claimed, unsuspended
 * installation, `hidden` when the installation does not list it, `unknown` while that is being asked, and null
 * when the App is not configured (nothing is said).
 */
export type RepositoryAccess =
  "visible" | "hidden" | "notInstalled" | "unknown" | null;

/**
 * For each of these `owner/name` repositories, what the App can do with it. The queries share their keys with
 * every other reader of `api.githubRepositories`, so the connector's form and its card ask once.
 */
export function useRepositoryAccess(
  names: string[],
): (name: string) => RepositoryAccess {
  const { org } = useSession();
  const status = useGitHubStatus();
  const configured = status.data?.configured === true;
  const unique = [
    ...new Map(names.map((name) => [name.toLowerCase(), name])).values(),
  ];
  const seen = useQueries({
    queries: unique.map((name) => ({
      queryKey: ["github-repositories", org, name],
      queryFn: () => api.githubRepositories(org, name),
      enabled: configured,
      retry: false,
    })),
  });

  return (name) => {
    if (!configured) return null;
    if (!hasInstallationOn(status.data, ownerOf(name))) return "notInstalled";
    const at = unique.findIndex((u) => u.toLowerCase() === name.toLowerCase());
    const items = seen[at]?.data?.items;
    if (!items) return "unknown";
    return items.some((r) => r.full_name.toLowerCase() === name.toLowerCase())
      ? "visible"
      : "hidden";
  };
}

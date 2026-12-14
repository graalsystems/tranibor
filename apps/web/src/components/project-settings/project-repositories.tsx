// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueries } from "@tanstack/react-query";
import Link from "next/link";
import {
  hasInstallationOn,
  InstallOnGitHub,
  ownerOf,
  useGitHubStatus,
} from "@/components/github-repo-field";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * The repositories a connector takes from its project (ADR 0298), and whether the Tranibor App sees each.
 * Nothing is asked here: they are declared once, in the project's settings.
 */
export function ProjectRepositories({
  repositories,
  slug,
  onOverride,
}: {
  repositories: string[];
  /** The project, for the link to where its repositories are declared; absent while it is being created. */
  slug?: string;
  onOverride: () => void;
}) {
  const { org } = useSession();
  const { t } = useMessages();
  const status = useGitHubStatus();
  const configured = status.data?.configured === true;
  const seen = useQueries({
    queries: repositories.map((name) => ({
      queryKey: ["github-repositories", org, name],
      queryFn: () => api.githubRepositories(org, name),
      enabled: configured,
      retry: false,
    })),
  });

  /** What the App can do with a repository; null while it is not known. */
  function access(name: string, index: number) {
    if (!configured) return null;
    if (!hasInstallationOn(status.data, ownerOf(name))) return "notInstalled";
    const items = seen[index]?.data?.items;
    if (!items) return null;
    return items.some((r) => r.full_name.toLowerCase() === name.toLowerCase())
      ? "visible"
      : "hidden";
  }

  return (
    <div className="space-y-2" data-testid="project-repositories">
      <p className="text-xs text-ink-muted">
        {t("project.connectorForm.fromProject")}
      </p>
      <ul className="divide-y divide-line rounded-md border border-line">
        {repositories.map((name, index) => {
          const state = access(name, index);
          return (
            <li
              key={name}
              className="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
            >
              <span className="font-mono text-sm break-all">{name}</span>
              {state === "visible" && (
                <span className="text-xs text-ok">
                  {t("project.connectorForm.repoVisible")}
                </span>
              )}
              {state === "hidden" && (
                <span className="text-xs text-warn">
                  {t("project.connectorForm.repoHidden")}
                </span>
              )}
              {state === "notInstalled" && (
                <span className="flex flex-wrap items-center gap-2 text-xs text-warn">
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
      <div className="flex flex-wrap gap-3 text-xs">
        {slug && (
          <Link
            href={`/p/${encodeURIComponent(slug)}/settings/general`}
            className="underline"
          >
            {t("project.connectorForm.changeRepositories")}
          </Link>
        )}
        <button type="button" className="underline" onClick={onOverride}>
          {t("project.connectorForm.otherRepository")}
        </button>
      </div>
    </div>
  );
}

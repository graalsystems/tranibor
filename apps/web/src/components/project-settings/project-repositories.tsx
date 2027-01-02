// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { InstallOnGitHub, ownerOf } from "@/components/github-repo-field";
import { useRepositoryAccess } from "@/components/project-settings/repository-access";
import { useMessages } from "@/lib/i18n";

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
  const { t } = useMessages();
  const access = useRepositoryAccess(repositories);

  return (
    <div className="space-y-2" data-testid="project-repositories">
      <p className="text-xs text-ink-muted">
        {t("project.connectorForm.fromProject")}
      </p>
      <ul className="divide-y divide-line rounded-md border border-line">
        {repositories.map((name) => {
          const state = access(name);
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

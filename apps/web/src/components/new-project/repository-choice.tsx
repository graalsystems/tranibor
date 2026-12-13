// SPDX-License-Identifier: Apache-2.0
"use client";

import { useId, useState } from "react";
import {
  GitHubRepoField,
  hasInstallationOn,
  InstallOnGitHub,
  ownerOf,
  useGitHubStatus,
} from "@/components/github-repo-field";
import { Button, Input } from "@/components/ui";
import { githubName } from "@/lib/connector-repository";
import { useMessages } from "@/lib/i18n";
import { repositoryUrl } from "@/lib/repositories";

/**
 * A repository of a new project: picked among those the Tranibor App sees, so that its connector can be
 * created with the project (ADR 0298), or typed. Once picked the list folds. A deployment without an App has
 * nothing to pick from: the repository is typed, as a name or a URL.
 */
export function RepositoryChoice({
  label,
  value,
  onChange,
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
}) {
  const id = useId();
  const { t } = useMessages();
  const status = useGitHubStatus();
  // null: nobody opened or closed the list yet.
  const [open, setOpen] = useState<boolean | null>(null);

  if (status.data?.configured !== true)
    return (
      <Input
        aria-label={label}
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="w-full"
      />
    );

  if (open ?? !value)
    return (
      <GitHubRepoField
        id={id}
        label={label}
        value={value}
        onChange={(chosen) => {
          setOpen(true);
          onChange(chosen ?? "");
        }}
        onPicked={() => setOpen(false)}
      />
    );

  const owner = ownerOf(githubName(repositoryUrl(value)) ?? "");
  return (
    <div className="space-y-2" data-testid="repository-chosen">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line px-3 py-2">
        <code className="font-mono break-all">{value}</code>
        <Button
          size="sm"
          aria-label={t("shell.newProject.changeRepository", { label })}
          onClick={() => setOpen(true)}
        >
          {t("shell.newProject.change")}
        </Button>
      </div>
      {owner && !hasInstallationOn(status.data, owner) && (
        <div
          className="flex flex-wrap items-center gap-2 text-xs text-warn"
          role="status"
        >
          <span>{t("partsA.githubRepo.notInstalledOn", { owner })}</span>
          <InstallOnGitHub />
        </div>
      )}
    </div>
  );
}

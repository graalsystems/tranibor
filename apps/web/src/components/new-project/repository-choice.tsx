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
import { githubUrl } from "@/lib/repositories";

/**
 * A repository of a new project, held and shown as its full URL whatever the forge: picked among those the
 * GitHub App sees, so that its connector can be created with the project (ADR 0298), or entered. Once picked
 * the list folds. A deployment without an App has nothing to pick from.
 */
export function RepositoryChoice({
  label,
  value,
  onChange,
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (url: string) => void;
  placeholder: string;
}) {
  const id = useId();
  const { t } = useMessages();
  const status = useGitHubStatus();
  const [mode, setMode] = useState<"pick" | "type" | "chosen">(
    value ? "chosen" : "pick",
  );
  const configured = status.data?.configured === true;
  const owner = ownerOf(githubName(value) ?? "");

  if (configured && mode === "pick")
    return (
      <GitHubRepoField
        id={id}
        label={label}
        value={githubName(value) ?? ""}
        onChange={(fullName) => {
          onChange(fullName ? githubUrl(fullName) : "");
          setMode("chosen");
        }}
        onType={() => setMode("type")}
      />
    );

  return (
    <div className="space-y-2">
      {configured && mode === "chosen" ? (
        <div
          className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line px-3 py-2"
          data-testid="repository-chosen"
        >
          <code className="font-mono break-all">{value}</code>
          <Button
            size="sm"
            aria-label={t("shell.newProject.changeRepository", { label })}
            onClick={() => setMode(githubName(value) ? "pick" : "type")}
          >
            {t("shell.newProject.change")}
          </Button>
        </div>
      ) : (
        <Input
          aria-label={label}
          value={value}
          placeholder={placeholder}
          onChange={(event) => {
            // Typed before the App was known: the field stays a field.
            setMode("type");
            onChange(event.target.value);
          }}
          className="w-full"
        />
      )}
      {configured && owner && !hasInstallationOn(status.data, owner) && (
        <div
          className="flex flex-wrap items-center gap-2 text-xs text-warn"
          role="status"
        >
          <span>{t("partsA.githubRepo.notInstalledOn", { owner })}</span>
          <InstallOnGitHub />
        </div>
      )}
      {configured && mode === "type" && (
        <button
          type="button"
          className="text-xs underline"
          onClick={() => setMode("pick")}
        >
          {t("shell.newProject.pickOnGitHub")}
        </button>
      )}
    </div>
  );
}

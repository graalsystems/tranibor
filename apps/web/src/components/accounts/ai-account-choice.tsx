// SPDX-License-Identifier: Apache-2.0
"use client";

import { useId } from "react";
import { ProjectsPicker } from "@/components/pickers/directory";
import { Alert, Field, Select } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { LentInOrganisation } from "@/lib/lent-subscriptions-query";
import type { LentSubscriptionChoice } from "@/lib/types";

type Serves = LentSubscriptionChoice["serves"];

const SERVES: { value: Serves; label: MessageKey }[] = [
  { value: "personal", label: "shell.aiAccounts.serves.personal" },
  { value: "projects", label: "shell.aiAccounts.serves.projects" },
  { value: "all", label: "shell.aiAccounts.serves.all" },
];

/** What the form starts from: what I chose, else the widest use my organisation accepts, which I can narrow
 * before anything is saved. The API's own default, for a client that says nothing, is the narrowest. */
export function firstChoice(
  chosen: LentSubscriptionChoice | null | undefined,
  inProjects: LentInOrganisation["inProjects"],
): LentSubscriptionChoice {
  return (
    chosen ?? {
      serves: inProjects ? "all" : "personal",
      projects: [],
      on_stop: "ask",
    }
  );
}

/** The same choice, whatever the order of its projects. */
export function sameChoice(a: LentSubscriptionChoice, b: LentSubscriptionChoice): boolean {
  const projects = (choice: LentSubscriptionChoice) => [...(choice.projects ?? [])].sort().join("\n");
  return a.serves === b.serves && a.on_stop === b.on_stop && projects(a) === projects(b);
}

/** A choice of projects that names none cannot be saved: the API refuses it. */
export function complete(choice: LentSubscriptionChoice): boolean {
  return choice.serves !== "projects" || (choice.projects ?? []).length > 0;
}

/**
 * Where an AI account of mine serves, and what follows when it stops answering (ADR 0303). A project is
 * offered only where the organisation's administrator lets personal accounts serve projects; one that masks
 * secrets is listed with why my account does not serve it.
 */
export function AiAccountChoice({
  org,
  choice,
  inProjects,
  projects,
  onChange,
}: {
  org: string;
  choice: LentSubscriptionChoice;
  inProjects: LentInOrganisation["inProjects"];
  projects: LentInOrganisation["projects"];
  onChange: (choice: LentSubscriptionChoice) => void;
}) {
  const { t } = useMessages();
  const group = useId();
  const refused = projects.filter((project) => project.refused);

  function pick(serves: Serves) {
    onChange({
      ...choice,
      serves,
      projects: serves === "projects" ? (choice.projects ?? []) : [],
    });
  }

  return (
    <div className="space-y-3 text-sm">
      <fieldset className="space-y-1">
        <legend className="text-xs text-ink-muted">{t("shell.aiAccounts.serves.legend")}</legend>
        {SERVES.map(({ value, label }) => (
          <label key={value} className="flex items-center gap-2 pointer-coarse:min-h-11">
            <input
              type="radio"
              name={group}
              checked={choice.serves === value}
              disabled={value !== "personal" && !inProjects && choice.serves !== value}
              onChange={() => pick(value)}
            />
            {t(label)}
          </label>
        ))}
        <p className="text-xs text-ink-muted">{t("shell.aiAccounts.serves.mine")}</p>
      </fieldset>
      {!inProjects && <Alert tone="neutral">{t("shell.aiAccounts.projectsOff")}</Alert>}
      {inProjects && choice.serves === "projects" && (
        <Field label={t("shell.aiAccounts.projects")} className="max-w-sm">
          {(props) => (
            <ProjectsPicker
              {...props}
              org={org}
              value={choice.projects ?? []}
              onChange={(chosen) => onChange({ ...choice, projects: [...chosen].sort() })}
            />
          )}
        </Field>
      )}
      {inProjects && choice.serves !== "personal" && refused.length > 0 && (
        <p className="text-xs text-ink-muted">
          {t("shell.aiAccounts.masked", {
            projects: refused.map((project) => project.name).join(", "),
          })}
        </p>
      )}
      <label className="flex max-w-sm flex-col gap-1">
        <span className="text-xs text-ink-muted">{t("shell.aiAccounts.onStop.label")}</span>
        <Select
          value={choice.on_stop ?? "ask"}
          onChange={(event) =>
            onChange({
              ...choice,
              on_stop: event.target.value === "organisation" ? "organisation" : "ask",
            })
          }
        >
          <option value="ask">{t("shell.aiAccounts.onStop.ask")}</option>
          <option value="organisation">{t("shell.aiAccounts.onStop.organisation")}</option>
        </Select>
      </label>
    </div>
  );
}

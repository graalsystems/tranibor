// SPDX-License-Identifier: Apache-2.0
"use client";

import { useId } from "react";
import { InfoTip } from "@/components/info-tip";
import { ProjectsPicker } from "@/components/pickers/directory";
import { Alert, Field, Select } from "@/components/ui";
import { percent } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { LentInOrganisation } from "@/lib/lent-subscriptions-query";
import type { LentSubscriptionChoice } from "@/lib/types";

type Serves = LentSubscriptionChoice["serves"];

const SERVES: { value: Serves; label: MessageKey }[] = [
  { value: "personal", label: "shell.aiAccounts.serves.personal" },
  { value: "projects", label: "shell.aiAccounts.serves.projects" },
  { value: "all", label: "shell.aiAccounts.serves.all" },
];

/** What a person may keep of their plan for themselves, in percent; the API takes any whole number up to 90. */
const RESERVES = [0, 10, 20, 50];
/** What a new connection proposes: my runs stop at 80 %, and the rest of the plan stays mine. */
const FIRST_RESERVE = 20;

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
      reserve_percent: FIRST_RESERVE,
      ask: false,
    }
  );
}

/** The same choice, whatever the order of its projects. */
export function sameChoice(a: LentSubscriptionChoice, b: LentSubscriptionChoice): boolean {
  const projects = (choice: LentSubscriptionChoice) => [...(choice.projects ?? [])].sort().join("\n");
  return (
    a.serves === b.serves &&
    a.on_stop === b.on_stop &&
    (a.reserve_percent ?? 0) === (b.reserve_percent ?? 0) &&
    (a.ask ?? false) === (b.ask ?? false) &&
    projects(a) === projects(b)
  );
}

/** A choice of projects that names none cannot be saved: the API refuses it. */
export function complete(choice: LentSubscriptionChoice): boolean {
  return choice.serves !== "projects" || (choice.projects ?? []).length > 0;
}

/**
 * Where an AI account of mine serves, whether it answers my questions in Ask too (ADR 0307), what I keep of it
 * for myself (ADR 0304) and what follows when it stops answering (ADR 0303). A project is offered only where the
 * organisation's administrator lets personal accounts serve projects; one that masks secrets is listed with why
 * my runs there do not use my account.
 */
export function AiAccountChoice({
  org,
  subscription,
  choice,
  inProjects,
  projects,
  onChange,
}: {
  org: string;
  /** The name a person knows this provider's subscription by. */
  subscription: string;
  choice: LentSubscriptionChoice;
  inProjects: LentInOrganisation["inProjects"];
  projects: LentInOrganisation["projects"];
  onChange: (choice: LentSubscriptionChoice) => void;
}) {
  const { t } = useMessages();
  const group = useId();
  const askHelp = useId();
  const reserveId = useId();
  const refused = projects.filter((project) => project.refused);
  const reserve = choice.reserve_percent ?? 0;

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
        <legend className="flex items-center gap-1 text-xs text-ink-muted">
          {t("shell.aiAccounts.serves.legend")}
          <InfoTip label={t("shell.infoTip.about", { title: t("shell.aiAccounts.serves.legend") })}>
            {t("shell.aiAccounts.serves.mine")}
          </InfoTip>
        </legend>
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
      <div className="flex items-center gap-1">
        <label className="flex items-center gap-2 pointer-coarse:min-h-11">
          <input
            type="checkbox"
            checked={choice.ask ?? false}
            aria-describedby={askHelp}
            onChange={(event) => onChange({ ...choice, ask: event.target.checked })}
          />
          {t("shell.aiAccounts.ask.label")}
        </label>
        <InfoTip id={askHelp} label={t("shell.infoTip.about", { title: t("shell.aiAccounts.ask.label") })}>
          {t("shell.aiAccounts.ask.help", { subscription })}
        </InfoTip>
      </div>
      <div className="flex max-w-sm flex-col gap-1">
        <span className="flex items-center gap-1">
          <label htmlFor={reserveId} className="text-xs text-ink-muted">
            {t("shell.aiAccounts.reserve.label")}
          </label>
          <InfoTip label={t("shell.infoTip.about", { title: t("shell.aiAccounts.reserve.label") })}>
            {t("shell.aiAccounts.reserve.help")}
          </InfoTip>
        </span>
        <Select
          id={reserveId}
          value={String(reserve)}
          onChange={(event) => onChange({ ...choice, reserve_percent: Number(event.target.value) })}
        >
          {[...new Set([...RESERVES, reserve])]
            .sort((a, b) => a - b)
            .map((kept) => (
              <option key={kept} value={kept}>
                {kept === 0
                  ? t("shell.aiAccounts.reserve.none")
                  : t("shell.aiAccounts.reserve.part", {
                      kept: percent(kept / 100),
                      limit: percent(1 - kept / 100),
                    })}
              </option>
            ))}
        </Select>
      </div>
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

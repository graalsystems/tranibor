// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useId, useState, type ReactNode } from "react";
import { InfoTip } from "@/components/info-tip";
import { Button, Card, Code, ErrorNote, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useHydrated } from "@/lib/use-hydrated";
import type { Org } from "@/lib/types";

/** The currencies the ledger holds itself: they need no declared rate (ADR 0214). */
const LEDGER = ["EUR", "USD"];

/**
 * Every currency this browser knows, the ledger's two first; the API is the judge of a code (ISO 4217).
 * The server's list is not the browser's (their ICU data differ), so the full one waits for hydration.
 */
function currencyCodes(selected: string, hydrated: boolean): string[] {
  const known =
    hydrated && typeof Intl.supportedValuesOf === "function"
      ? Intl.supportedValuesOf("currency")
      : [];
  return [...new Set([...LEDGER, selected, ...known])];
}

/** A choice of the form: its value as the select holds it ("" is the API's `null`), and what it means. */
interface Option {
  value: string;
  label: MessageKey;
  meaning?: MessageKey;
}

/** The console's language for a member who chose none (ADR 0241); "" is each person's browser. */
const LANGUAGES: Option[] = [
  { value: "", label: "admin.orgLanguage.option.browser" },
  { value: "en", label: "admin.orgLanguage.option.en" },
  { value: "fr", label: "admin.orgLanguage.option.fr" },
];

/** Who a discussion may propose to start a workflow for (S63-60, ADR 0158 amended). */
const START_WORKFLOWS: Option[] = [
  {
    value: "person",
    label: "admin.startWorkflows.option.person",
    meaning: "admin.startWorkflows.meaning.person",
  },
  {
    value: "bound",
    label: "admin.startWorkflows.option.bound",
    meaning: "admin.startWorkflows.meaning.bound",
  },
];

/** Who creates a project (ADR 0382). */
const PROJECT_CREATION: Option[] = [
  {
    value: "admins",
    label: "admin.projectCreation.option.admins",
    meaning: "admin.projectCreation.meaning.admins",
  },
  {
    value: "members",
    label: "admin.projectCreation.option.members",
    meaning: "admin.projectCreation.meaning.members",
  },
];

/** Whether a member installs apps with their own account (ADR 0401). */
const PERSONAL_APPS: Option[] = [
  { value: "on", label: "admin.personalApps.option.on", meaning: "admin.personalApps.meaning.on" },
  { value: "off", label: "admin.personalApps.option.off", meaning: "admin.personalApps.meaning.off" },
];

/** Who turns an organisation connector on for a project (ADR 0393). */
const CONNECTORS_ENABLING: Option[] = [
  {
    value: "owners",
    label: "admin.connectorsEnabling.option.owners",
    meaning: "admin.connectorsEnabling.meaning.owners",
  },
  {
    value: "administrators",
    label: "admin.connectorsEnabling.option.administrators",
    meaning: "admin.connectorsEnabling.meaning.administrators",
  },
];

/** The projects a member's own AI subscription may serve (ADR 0303 §3); "" is none, the default. */
const PERSONAL_ACCOUNTS: Option[] = [
  {
    value: "",
    label: "admin.personalAccounts.option.off",
    meaning: "admin.personalAccounts.meaning.off",
  },
  {
    value: "unmasked_projects",
    label: "admin.personalAccounts.option.unmasked",
    meaning: "admin.personalAccounts.meaning.unmasked",
  },
  {
    value: "every_project",
    label: "admin.personalAccounts.option.every",
    meaning: "admin.personalAccounts.meaning.every",
  },
];

/** Whether agents may call their run's tools from a script (S57-05b, ADR 0122 §6); "" is the deployment's default. */
const TOOL_SCRIPTS: Option[] = [
  {
    value: "",
    label: "admin.toolScripts.option.default",
    meaning: "admin.toolScripts.meaning.default",
  },
  {
    value: "enabled",
    label: "admin.toolScripts.option.enabled",
    meaning: "admin.toolScripts.meaning.enabled",
  },
  {
    value: "disabled",
    label: "admin.toolScripts.option.disabled",
    meaning: "admin.toolScripts.meaning.disabled",
  },
];

/** The bounds the API holds a person's writes a day to (ADR 0030, ADR 0131). */
const DEFAULT_WRITES = 500;
const MAX_WRITES = 10_000;

interface Draft {
  name: string;
  currency: string;
  rate: string;
  language: string;
  start_workflows: string;
  project_creation: string;
  personal_apps: string;
  connectors_enabling: string;
  project_subscriptions: string;
  tool_scripts: string;
  mcp_writes_per_day: string;
}

function draftOf(org: Org | undefined): Draft {
  return {
    name: org?.name ?? "",
    currency: org?.currency ?? "EUR",
    rate: org?.fx_rate ? String(org.fx_rate) : "",
    language: org?.language ?? "",
    start_workflows: org?.start_workflows ?? "person",
    project_creation: org?.project_creation ?? "admins",
    personal_apps: org?.personal_apps ?? "on",
    connectors_enabling: org?.connectors_enabling ?? "owners",
    project_subscriptions: org?.project_subscriptions ?? "",
    tool_scripts: org?.tool_scripts ?? "",
    mcp_writes_per_day: String(org?.mcp_writes_per_day ?? DEFAULT_WRITES),
  };
}

type Patch = Parameters<typeof api.updateOrg>[1];

/**
 * What `PATCH /orgs/{org}` carries: only what the person changed, so a save never writes back a setting
 * another administrator changed meanwhile. The rate goes with its currency (ADR 0214).
 */
export function changes(stored: Draft, draft: Draft): Patch {
  const patch: Record<string, unknown> = {};
  if (draft.name.trim() !== stored.name) patch.name = draft.name.trim();
  const declares = !LEDGER.includes(draft.currency);
  if (
    draft.currency !== stored.currency ||
    (declares && draft.rate !== stored.rate)
  ) {
    patch.currency = draft.currency;
    if (declares) patch.fx_rate = Number(draft.rate);
  }
  for (const key of [
    "start_workflows",
    "project_creation",
    "personal_apps",
    "connectors_enabling",
  ] as const)
    if (draft[key] !== stored[key]) patch[key] = draft[key];
  for (const key of [
    "language",
    "project_subscriptions",
    "tool_scripts",
  ] as const)
    if (draft[key] !== stored[key]) patch[key] = draft[key] || null;
  if (draft.mcp_writes_per_day !== stored.mcp_writes_per_day)
    patch.mcp_writes_per_day = Number(draft.mcp_writes_per_day);
  return patch as Patch;
}

/**
 * The organisation's settings (owner review of 2026-12-22): five cards of the overview, each with its own
 * Save, are one form with one Save. Its administrator changes them; anyone else reads them. What a setting
 * is about is behind its (i); what the choice means stays in the page, since it changes with the choice.
 */
export function OrgSettings({
  org,
  canEdit,
}: {
  org: string;
  canEdit: boolean;
}) {
  const { orgs } = useSession();
  const client = useQueryClient();
  const { t } = useMessages();
  const current = (orgs ?? []).find((o) => o.slug === org);
  const stored = draftOf(current);
  const [picked, setPicked] = useState<Partial<Draft>>({});
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const hydrated = useHydrated();
  const draft: Draft = { ...stored, ...picked };
  // Spend is measured in USD: any other currency is shown at the rate the organisation declares (ADR 0214).
  const declares = !LEDGER.includes(draft.currency);
  const sameCurrency = draft.currency === stored.currency;
  if (declares && !sameCurrency && picked.rate === undefined) draft.rate = "";
  const rate = Number(draft.rate);
  const name = draft.name.trim();
  const writes = Number(draft.mcp_writes_per_day);
  const writesValid =
    Number.isInteger(writes) && writes >= 1 && writes <= MAX_WRITES;
  const valid =
    writesValid &&
    name.length >= 1 &&
    name.length <= 200 &&
    (!declares ||
      (draft.rate.trim() !== "" && Number.isFinite(rate) && rate > 0));
  const patch = changes(stored, draft);
  const changed = Object.keys(patch).length > 0;

  const set = (key: keyof Draft) => (value: string) => {
    setPicked((before) => ({ ...before, [key]: value }));
    setSaved(false);
  };

  async function save() {
    setError(null);
    setSaved(false);
    setSaving(true);
    try {
      await api.updateOrg(org, patch);
      await client.invalidateQueries({ queryKey: ["orgs"] });
      setPicked({});
      setSaved(true);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    } finally {
      setSaving(false);
    }
  }

  const choice = (key: keyof Draft, options: Option[]) => ({
    value: draft[key],
    options,
    disabled: !canEdit,
    onPick: set(key),
  });

  return (
    <form
      className="space-y-4"
      data-testid="org-settings"
      onSubmit={(event) => {
        event.preventDefault();
        if (canEdit && valid && changed && !saving) void save();
      }}
    >
      <Card title={t("admin.organisation.title")}>
        <Row label={t("admin.organisation.displayName")}>
          {(id) => (
            <Input
              id={id}
              value={draft.name}
              maxLength={200}
              disabled={!canEdit}
              onChange={(event) => set("name")(event.target.value)}
              className="w-full"
            />
          )}
        </Row>
        <Row label={t("admin.organisation.currency")}>
          {(id) => (
            <Select
              id={id}
              value={draft.currency}
              disabled={!canEdit}
              onChange={(event) => set("currency")(event.target.value)}
              className="w-full"
            >
              {currencyCodes(draft.currency, hydrated).map((code) => (
                <option key={code} value={code}>
                  {code}
                </option>
              ))}
            </Select>
          )}
        </Row>
        {declares && (
          <Row
            label={t("admin.organisation.rate", { currency: draft.currency })}
            note={
              <span data-testid="rate-note">
                {sameCurrency && current?.fx_rate_set_on
                  ? t("admin.organisation.rateNoteSet", {
                      currency: draft.currency,
                      date: current.fx_rate_set_on,
                    })
                  : t("admin.organisation.rateNote", {
                      currency: draft.currency,
                    })}
              </span>
            }
          >
            {(id) => (
              <Input
                id={id}
                inputMode="decimal"
                value={draft.rate}
                disabled={!canEdit}
                onChange={(event) => set("rate")(event.target.value)}
                className="w-full"
              />
            )}
          </Row>
        )}
        <ChoiceRow
          label={t("admin.orgLanguage.title")}
          about={t("admin.orgLanguage.intro")}
          {...choice("language", LANGUAGES)}
        />
      </Card>
      <Card title={t("admin.settings.runRules")}>
        <ChoiceRow
          label={t("admin.projectCreation.label")}
          about={t("admin.projectCreation.intro")}
          testid="org-project-creation-meaning"
          {...choice("project_creation", PROJECT_CREATION)}
        />
        <ChoiceRow
          label={t("admin.personalApps.label")}
          about={t("admin.personalApps.intro")}
          testid="org-personal-apps-meaning"
          {...choice("personal_apps", PERSONAL_APPS)}
        />
        <ChoiceRow
          label={t("admin.connectorsEnabling.label")}
          about={t("admin.connectorsEnabling.intro")}
          testid="org-connectors-enabling-meaning"
          {...choice("connectors_enabling", CONNECTORS_ENABLING)}
        />
        <ChoiceRow
          label={t("admin.startWorkflows.label")}
          about={
            <>
              {t("admin.startWorkflows.intro")}{" "}
              <Code>metadata.requestable: false</Code>.
            </>
          }
          testid="org-start-workflows-meaning"
          {...choice("start_workflows", START_WORKFLOWS)}
        />
        <ChoiceRow
          label={t("admin.personalAccounts.label")}
          about={t("admin.personalAccounts.intro")}
          testid="org-personal-ai-accounts-meaning"
          {...choice("project_subscriptions", PERSONAL_ACCOUNTS)}
        />
        <ChoiceRow
          label={t("admin.toolScripts.title")}
          about={
            <>
              {t("admin.toolScripts.intro")}{" "}
              {t("admin.toolScripts.operatorBrake")} (
              <Code>runner.toolScripts.allowed: false</Code>).
            </>
          }
          testid="org-tool-scripts-meaning"
          {...choice("tool_scripts", TOOL_SCRIPTS)}
        />
        <Row
          label={t("admin.mcpWrites.label")}
          about={t("admin.mcpWrites.intro")}
          note={
            writesValid ? undefined : (
              <span role="alert" className="text-danger-text">
                {t("admin.mcpWrites.invalid")}
              </span>
            )
          }
        >
          {(id) => (
            <Input
              id={id}
              type="number"
              min={1}
              max={MAX_WRITES}
              step={1}
              value={draft.mcp_writes_per_day}
              disabled={!canEdit}
              onChange={(event) =>
                set("mcp_writes_per_day")(event.target.value)
              }
              className="w-full"
            />
          )}
        </Row>
      </Card>
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex flex-wrap items-center justify-end gap-3">
        <p role="status" className="text-sm text-ink-muted">
          {canEdit
            ? saved && t("admin.settings.saved")
            : t("admin.common.onlyOrgAdmin")}
        </p>
        {canEdit && (
          <Button
            tone="primary"
            type="submit"
            disabled={!valid || !changed || saving}
          >
            {t("admin.settings.save")}
          </Button>
        )}
      </div>
    </form>
  );
}

/** One setting: its label and what it means on the left, its control on the right; stacked on a phone. */
function Row({
  label,
  about,
  note,
  children,
}: {
  label: string;
  about?: ReactNode;
  note?: ReactNode;
  children: (id: string) => ReactNode;
}) {
  const { t } = useMessages();
  const id = useId();
  return (
    <div className="grid items-start gap-x-8 gap-y-2 border-t border-line py-3 first:border-t-0 last:pb-0 md:grid-cols-[1fr_24rem]">
      <div className="space-y-0.5">
        <div className="flex items-center gap-1">
          <label htmlFor={id} className="text-sm">
            {label}
          </label>
          {about != null && (
            <InfoTip label={t("admin.settings.about", { title: label })}>
              {about}
            </InfoTip>
          )}
        </div>
        {note != null && (
          <p className="max-w-prose text-xs text-ink-muted">{note}</p>
        )}
      </div>
      {children(id)}
    </div>
  );
}

function ChoiceRow({
  label,
  about,
  testid,
  value,
  options,
  disabled,
  onPick,
}: {
  label: string;
  about: ReactNode;
  testid?: string;
  value: string;
  options: Option[];
  disabled: boolean;
  onPick: (value: string) => void;
}) {
  const { t } = useMessages();
  const meaning = options.find((option) => option.value === value)?.meaning;
  return (
    <Row
      label={label}
      about={about}
      note={meaning && <span data-testid={testid}>{t(meaning)}</span>}
    >
      {(id) => (
        <Select
          id={id}
          value={value}
          disabled={disabled}
          onChange={(event) => onPick(event.target.value)}
          className="w-full"
        >
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {t(option.label)}
            </option>
          ))}
        </Select>
      )}
    </Row>
  );
}

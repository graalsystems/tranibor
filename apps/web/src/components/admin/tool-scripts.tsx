// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, Code, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Org } from "@/lib/types";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

/** The organisation's choice; `null` follows the deployment's default. */
export type OrgToolScripts = NonNullable<Org["tool_scripts"]> | null;

/** The select's value for each choice: the empty string is the deployment's default. */
const OPTIONS: { value: string; label: MessageKey }[] = [
  { value: "", label: "admin.toolScripts.option.default" },
  { value: "enabled", label: "admin.toolScripts.option.enabled" },
  { value: "disabled", label: "admin.toolScripts.option.disabled" },
];

/** What each choice means for the organisation's runs. */
export function toolScriptsMeaning(
  choice: OrgToolScripts,
  t: Translate = english,
): string {
  if (choice === "enabled") return t("admin.toolScripts.meaning.enabled");
  if (choice === "disabled") return t("admin.toolScripts.meaning.disabled");
  return t("admin.toolScripts.meaning.default");
}

/**
 * Whether the organisation's agents may call their run's tools from a script (S57-05b, ADR 0122 §6):
 * Enabled, Disabled, or the deployment's default. Its administrator saves it with `PATCH /orgs/{org}`
 * (`tool_scripts`); anyone else reads it. The deployment's operator keeps a brake this page does not see.
 */
export function OrgToolScriptsCard({
  org,
  canEdit,
}: {
  org: string;
  canEdit: boolean;
}) {
  const { orgs } = useSession();
  const client = useQueryClient();
  const { t } = useMessages();
  const stored: OrgToolScripts =
    (orgs ?? []).find((o) => o.slug === org)?.tool_scripts ?? null;
  const [picked, setPicked] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const shown = picked ?? stored ?? "";
  const choice: OrgToolScripts =
    shown === "enabled" || shown === "disabled" ? shown : null;

  async function save() {
    setError(null);
    setSaved(false);
    try {
      await api.updateOrg(org, { tool_scripts: choice });
      await client.invalidateQueries({ queryKey: ["orgs"] });
      setPicked(null);
      setSaved(true);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    }
  }

  return (
    <Card title={t("admin.toolScripts.title")}>
      <form
        className="space-y-3 text-sm"
        data-testid="org-tool-scripts"
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit) void save();
        }}
      >
        <p className="text-ink-muted">{t("admin.toolScripts.intro")}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("admin.toolScripts.title")}
            </span>
            <Select
              value={shown}
              disabled={!canEdit}
              onChange={(event) => {
                setPicked(event.target.value);
                setSaved(false);
              }}
            >
              {OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {t(option.label)}
                </option>
              ))}
            </Select>
          </label>
          {canEdit && (
            <Button
              size="sm"
              tone="primary"
              type="submit"
              disabled={choice === stored}
            >
              {t("admin.toolScripts.save")}
            </Button>
          )}
        </div>
        <p
          className="text-xs text-ink-muted"
          data-testid="org-tool-scripts-meaning"
        >
          {toolScriptsMeaning(choice, t)}
        </p>
        <p className="text-xs text-ink-muted">
          {t("admin.toolScripts.operatorBrake")} (
          <Code>runner.toolScripts.allowed: false</Code>).
          {!canEdit && ` ${t("admin.common.onlyOrgAdmin")}`}
        </p>
        {saved && (
          <p className="text-xs text-ink-muted">
            {t("admin.toolScripts.saved")}
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

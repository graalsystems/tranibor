// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Org } from "@/lib/types";

/** Whether a person's recipe may name tools: call their connectors through the tool bridge. */
export type Automations = NonNullable<Org["automations"]>;

const CHOICES: readonly Automations[] = ["off", "on"];

/** The organisation's `automations` as the session read it: `off` unless it says `on`. */
export function useAutomations(org: string | null | undefined): Automations {
  const { orgs } = useSession();
  return (orgs ?? []).find((o) => o.slug === org)?.automations === "on" ? "on" : "off";
}

/**
 * Whether the recipes of the organisation's members may call their connectors (S102-10, ADR 0334 §8), `off` until an
 * administrator turns it on. Off, a make reads the discussion's files only, as before ADR 0334, and a recipe that names
 * tools is refused when it is proposed, run again or scheduled. Saved with `PATCH /orgs/{org}` (`automations`); the
 * server reads it at every start of a recipe and every call its run makes.
 */
export function OrgAutomationsCard({ org, canEdit }: { org: string; canEdit: boolean }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const stored = useAutomations(org);
  const [picked, setPicked] = useState<Automations | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const choice = picked ?? stored;

  async function save() {
    setError(null);
    setSaved(false);
    try {
      await api.updateOrg(org, { automations: choice });
      await client.invalidateQueries({ queryKey: ["orgs"] });
      setPicked(null);
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("admin.policyCeiling.refused"));
    }
  }

  return (
    <Card id="automations" title={t("admin.automations.title")}>
      <form
        className="space-y-3 text-sm"
        data-testid="org-automations"
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit) void save();
        }}
      >
        <p className="text-ink-muted">{t("admin.automations.intro")}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.automations.label")}</span>
            <Select
              value={choice}
              disabled={!canEdit}
              onChange={(event) => {
                setPicked(event.target.value === "on" ? "on" : "off");
                setSaved(false);
              }}
            >
              {CHOICES.map((each) => (
                <option key={each} value={each}>
                  {t(`admin.automations.option.${each}`)}
                </option>
              ))}
            </Select>
          </label>
          {canEdit && (
            <Button size="sm" tone="primary" type="submit" disabled={choice === stored}>
              {t("admin.automations.save")}
            </Button>
          )}
        </div>
        <p className="text-xs text-ink-muted" data-testid="org-automations-meaning">
          {t(`admin.automations.meaning.${choice}`)}
        </p>
        {!canEdit && <p className="text-xs text-ink-muted">{t("admin.common.onlyOrgAdmin")}</p>}
        {saved && <p className="text-xs text-ink-muted">{t("admin.automations.saved")}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

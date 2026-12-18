// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Org } from "@/lib/types";

type Stored = NonNullable<Org["project_subscriptions"]> | null;

const OPTIONS: { value: Stored; label: MessageKey; meaning: MessageKey }[] = [
  {
    value: null,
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

/**
 * The projects a member's own AI subscription may serve (ADR 0303 §3): none, the default, those that do not mask
 * secrets, or every one. Its administrator saves it with `PATCH /orgs/{org}` (`project_subscriptions`); anyone
 * else reads it.
 */
export function OrgPersonalAiAccountsCard({ org, canEdit }: { org: string; canEdit: boolean }) {
  const { orgs } = useSession();
  const client = useQueryClient();
  const { t } = useMessages();
  const stored: Stored = (orgs ?? []).find((o) => o.slug === org)?.project_subscriptions ?? null;
  const [picked, setPicked] = useState<{ value: Stored } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const choice = picked ? picked.value : stored;
  const option = OPTIONS.find(({ value }) => value === choice) ?? OPTIONS[0]!;

  async function save() {
    setError(null);
    setSaved(false);
    try {
      await api.updateOrg(org, { project_subscriptions: choice });
      await client.invalidateQueries({ queryKey: ["orgs"] });
      setPicked(null);
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("admin.policyCeiling.refused"));
    }
  }

  return (
    <Card title={t("admin.personalAccounts.title")}>
      <form
        className="space-y-3 text-sm"
        data-testid="org-personal-ai-accounts"
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit) void save();
        }}
      >
        <p className="text-ink-muted">{t("admin.personalAccounts.intro")}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.personalAccounts.label")}</span>
            <Select
              value={option.value ?? ""}
              disabled={!canEdit}
              onChange={(event) => {
                const next = OPTIONS.find(({ value }) => (value ?? "") === event.target.value);
                setPicked({ value: next?.value ?? null });
                setSaved(false);
              }}
            >
              {OPTIONS.map(({ value, label }) => (
                <option key={label} value={value ?? ""}>
                  {t(label)}
                </option>
              ))}
            </Select>
          </label>
          {canEdit && (
            <Button size="sm" tone="primary" type="submit" disabled={choice === stored}>
              {t("admin.personalAccounts.save")}
            </Button>
          )}
        </div>
        <p className="text-xs text-ink-muted" data-testid="org-personal-ai-accounts-meaning">
          {t(option.meaning)}
        </p>
        {!canEdit && <p className="text-xs text-ink-muted">{t("admin.common.onlyOrgAdmin")}</p>}
        {saved && <p className="text-xs text-ink-muted">{t("admin.personalAccounts.saved")}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

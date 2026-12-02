// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Org } from "@/lib/types";

/** The organisation's console language, or "" for each person's browser. */
type Choice = NonNullable<Org["language"]> | "";

const OPTIONS: { value: Choice; label: MessageKey }[] = [
  { value: "", label: "admin.orgLanguage.option.browser" },
  { value: "en", label: "admin.orgLanguage.option.en" },
  { value: "fr", label: "admin.orgLanguage.option.fr" },
];

/**
 * The language the console speaks to a member who chose none (ADR 0241): English, French, or each
 * person's browser (the default). Its administrator saves it with `PATCH /orgs/{org}` (`language`); a
 * person's own choice, in the account menu, always wins.
 */
export function OrgLanguageCard({
  org,
  canEdit,
}: {
  org: string;
  canEdit: boolean;
}) {
  const { orgs } = useSession();
  const client = useQueryClient();
  const { t } = useMessages();
  const stored: Choice =
    (orgs ?? []).find((o) => o.slug === org)?.language ?? "";
  const [picked, setPicked] = useState<Choice | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const choice = picked ?? stored;

  async function save() {
    setError(null);
    setSaved(false);
    try {
      await api.updateOrg(org, { language: choice === "" ? null : choice });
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
    <Card title={t("admin.orgLanguage.title")}>
      <form
        className="space-y-3 text-sm"
        data-testid="org-language"
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit) void save();
        }}
      >
        <p className="text-ink-muted">{t("admin.orgLanguage.intro")}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("admin.orgLanguage.label")}
            </span>
            <Select
              value={choice}
              disabled={!canEdit}
              onChange={(event) => {
                const value = event.target.value;
                setPicked(value === "en" || value === "fr" ? value : "");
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
              {t("admin.orgLanguage.save")}
            </Button>
          )}
        </div>
        {!canEdit && (
          <p className="text-xs text-ink-muted">
            {t("admin.common.onlyOrgAdmin")}
          </p>
        )}
        {saved && (
          <p className="text-xs text-ink-muted">
            {t("admin.orgLanguage.saved")}
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

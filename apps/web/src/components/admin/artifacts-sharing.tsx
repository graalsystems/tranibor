// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Org } from "@/lib/types";

/** Which versions of a person's artifacts may be shared. */
export type ArtifactsSharing = NonNullable<Org["artifacts_sharing"]>;

const CHOICES: readonly ArtifactsSharing[] = ["all", "not_restricted", "off"];

/**
 * What the organisation lets its members share of their artifacts (S95-05 and S95-07, ADR 0295 §10): everything
 * (the default), only what is not restricted, or nothing. Its administrator saves it with `PATCH /orgs/{org}`
 * (`artifacts_sharing`); anyone else reads it. The server reads it at every share and at every read.
 */
export function OrgArtifactsSharingCard({ org, canEdit }: { org: string; canEdit: boolean }) {
  const { orgs } = useSession();
  const client = useQueryClient();
  const { t } = useMessages();
  const stored: ArtifactsSharing = (orgs ?? []).find((o) => o.slug === org)?.artifacts_sharing ?? "all";
  const [picked, setPicked] = useState<ArtifactsSharing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const choice = picked ?? stored;

  async function save() {
    setError(null);
    setSaved(false);
    try {
      await api.updateOrg(org, { artifacts_sharing: choice });
      await client.invalidateQueries({ queryKey: ["orgs"] });
      setPicked(null);
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("admin.policyCeiling.refused"));
    }
  }

  return (
    <Card title={t("admin.artifactsSharing.title")}>
      <form
        className="space-y-3 text-sm"
        data-testid="org-artifacts-sharing"
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit) void save();
        }}
      >
        <p className="text-ink-muted">{t("admin.artifactsSharing.intro")}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.artifactsSharing.label")}</span>
            <Select
              value={choice}
              disabled={!canEdit}
              onChange={(event) => {
                setPicked(CHOICES.find((each) => each === event.target.value) ?? "all");
                setSaved(false);
              }}
            >
              {CHOICES.map((each) => (
                <option key={each} value={each}>
                  {t(`admin.artifactsSharing.option.${each}`)}
                </option>
              ))}
            </Select>
          </label>
          {canEdit && (
            <Button size="sm" tone="primary" type="submit" disabled={choice === stored}>
              {t("admin.artifactsSharing.save")}
            </Button>
          )}
        </div>
        <p className="text-xs text-ink-muted" data-testid="org-artifacts-sharing-meaning">
          {t(`admin.artifactsSharing.meaning.${choice}`)}
        </p>
        {!canEdit && <p className="text-xs text-ink-muted">{t("admin.common.onlyOrgAdmin")}</p>}
        {saved && <p className="text-xs text-ink-muted">{t("admin.artifactsSharing.saved")}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

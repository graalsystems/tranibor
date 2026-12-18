// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Org } from "@/lib/types";

/** Whether a page reaches the records its manifest declares. */
export type ArtifactsRecords = NonNullable<Org["artifacts_records"]>;

const CHOICES: readonly ArtifactsRecords[] = ["off", "on"];

/**
 * Whether a page a model wrote reaches its records through the console (S97-09e, ADR 0314 §6), `off` until an
 * administrator turns it on, with what turning it on leaves open: a page that runs can send what it holds out
 * through a WebRTC data channel, which no browser blocks (ADR 0301, finding 5), and a page with records holds what
 * its readers wrote. Saved with `PATCH /orgs/{org}` (`artifacts_records`); the server reads it each time a page's
 * address is made. Whatever is chosen, a page runs only where "Web pages and diagrams" lets it, and a reader's page
 * waits until the owner opened that version.
 */
export function OrgArtifactsRecordsCard({ org, canEdit }: { org: string; canEdit: boolean }) {
  const { orgs } = useSession();
  const client = useQueryClient();
  const { t } = useMessages();
  const stored: ArtifactsRecords = (orgs ?? []).find((o) => o.slug === org)?.artifacts_records === "on" ? "on" : "off";
  const [picked, setPicked] = useState<ArtifactsRecords | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const choice = picked ?? stored;

  async function save() {
    setError(null);
    setSaved(false);
    try {
      await api.updateOrg(org, { artifacts_records: choice });
      await client.invalidateQueries({ queryKey: ["orgs"] });
      setPicked(null);
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("admin.policyCeiling.refused"));
    }
  }

  return (
    <Card id="page-records" title={t("admin.artifactsRecords.title")}>
      <form
        className="space-y-3 text-sm"
        data-testid="org-artifacts-records"
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit) void save();
        }}
      >
        <p className="text-ink-muted">{t("admin.artifactsRecords.intro")}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.artifactsRecords.label")}</span>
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
                  {t(`admin.artifactsRecords.option.${each}`)}
                </option>
              ))}
            </Select>
          </label>
          {canEdit && (
            <Button size="sm" tone="primary" type="submit" disabled={choice === stored}>
              {t("admin.artifactsRecords.save")}
            </Button>
          )}
        </div>
        <p className="text-xs text-ink-muted" data-testid="org-artifacts-records-meaning">
          {t(`admin.artifactsRecords.meaning.${choice}`)}
        </p>
        <p className="text-xs text-ink-muted" data-testid="org-artifacts-records-risk">
          {t("admin.artifactsRecords.risk")}
        </p>
        {!canEdit && <p className="text-xs text-ink-muted">{t("admin.common.onlyOrgAdmin")}</p>}
        {saved && <p className="text-xs text-ink-muted">{t("admin.artifactsRecords.saved")}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

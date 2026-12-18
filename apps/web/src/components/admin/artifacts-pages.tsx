// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Org } from "@/lib/types";

/** Which pages and diagrams a model wrote run in the console. */
export type ArtifactsPages = NonNullable<Org["artifacts_pages"]>;

const CHOICES: readonly ArtifactsPages[] = ["not_sourced", "all", "off"];

/**
 * Which pages and diagrams Ask or a step wrote run in the console's frame (S95-15, ADR 0301 points 2 and 11), with
 * the two things its administrator must know: which never run, and that one that runs can send out what it shows.
 * Saved with `PATCH /orgs/{org}` (`artifacts_pages`); the server reads it at every page that is opened. Where the
 * deployment declares no host for pages nothing runs, whatever is chosen, and the card says so.
 */
export function OrgArtifactsPagesCard({ org, canEdit }: { org: string; canEdit: boolean }) {
  const { orgs } = useSession();
  const client = useQueryClient();
  const { t } = useMessages();
  const stored: ArtifactsPages = (orgs ?? []).find((o) => o.slug === org)?.artifacts_pages ?? "not_sourced";
  const [picked, setPicked] = useState<ArtifactsPages | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const choice = picked ?? stored;
  const edition = useQuery({ queryKey: ["edition"], queryFn: () => api.edition() });

  async function save() {
    setError(null);
    setSaved(false);
    try {
      await api.updateOrg(org, { artifacts_pages: choice });
      await client.invalidateQueries({ queryKey: ["orgs"] });
      setPicked(null);
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("admin.policyCeiling.refused"));
    }
  }

  return (
    <Card id="running-pages" title={t("admin.artifactsPages.title")}>
      <form
        className="space-y-3 text-sm"
        data-testid="org-artifacts-pages"
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit) void save();
        }}
      >
        <p className="text-ink-muted">{t("admin.artifactsPages.intro")}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.artifactsPages.label")}</span>
            <Select
              value={choice}
              disabled={!canEdit}
              onChange={(event) => {
                setPicked(CHOICES.find((each) => each === event.target.value) ?? "not_sourced");
                setSaved(false);
              }}
            >
              {CHOICES.map((each) => (
                <option key={each} value={each}>
                  {t(`admin.artifactsPages.option.${each}`)}
                </option>
              ))}
            </Select>
          </label>
          {canEdit && (
            <Button size="sm" tone="primary" type="submit" disabled={choice === stored}>
              {t("admin.artifactsPages.save")}
            </Button>
          )}
        </div>
        <p className="text-xs text-ink-muted" data-testid="org-artifacts-pages-meaning">
          {t(`admin.artifactsPages.meaning.${choice}`)}
        </p>
        <p className="text-xs text-ink-muted" data-testid="org-artifacts-pages-reports">
          {t("admin.artifactsPages.reports")}
        </p>
        {edition.data?.pages?.available === false && <p className="text-xs text-ink-muted">{t("admin.artifactsPages.noHost")}</p>}
        {!canEdit && <p className="text-xs text-ink-muted">{t("admin.common.onlyOrgAdmin")}</p>}
        {saved && <p className="text-xs text-ink-muted">{t("admin.artifactsPages.saved")}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

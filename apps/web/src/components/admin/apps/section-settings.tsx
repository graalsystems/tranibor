// SPDX-License-Identifier: Apache-2.0
"use client";

/** The organisation's two settings for apps (S112-34): the transcription model, and partner pages. */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { said } from "./common";

export function AppSettings({ org }: { org: string }) {
  const { orgs } = useSession();
  const client = useQueryClient();
  const { t } = useMessages();
  const here = (orgs ?? []).find((o) => o.slug === org);
  const stored = { model: here?.apps_transcription_model ?? "", pages: (here?.app_pages ?? "on") === "on" };
  const [picked, setPicked] = useState<typeof stored | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const value = picked ?? stored;
  const catalogue = useQuery({ queryKey: ["model-catalogue", org], queryFn: () => api.modelCatalogue(org) });
  const audio = (catalogue.data?.entries ?? []).filter(
    (entry) => entry.enabled && entry.gateway?.input_modalities?.includes("audio"),
  );
  const change = (next: Partial<typeof stored>) => {
    setPicked({ ...value, ...next });
    setSaved(false);
  };

  async function save() {
    setError(null);
    try {
      await api.updateOrg(org, { apps_transcription_model: value.model || null, app_pages: value.pages ? "on" : "off" });
      await client.invalidateQueries({ queryKey: ["orgs"] });
      setSaved(true);
    } catch (cause) {
      setError(said(cause, t("appsAdmin.refused")));
    }
  }

  return (
    <Card id="apps-settings" data-testid="apps-settings" title={t("appsAdmin.settings.title")}>
      <form
        className="space-y-3 text-sm"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <label className="flex max-w-md flex-col gap-1">
          <span className="text-xs text-ink-muted">{t("appsAdmin.settings.transcription")}</span>
          <Select value={value.model} onChange={(event) => change({ model: event.target.value })}>
            <option value="">{t("appsAdmin.settings.noTranscription")}</option>
            {/* A stored model the catalogue no longer offers stays shown, or saving would drop it unseen. */}
            {value.model && !audio.some((entry) => entry.model_name === value.model) && (
              <option value={value.model}>{value.model}</option>
            )}
            {audio.map((entry) => (
              <option key={entry.model_name} value={entry.model_name}>
                {entry.display_name}
              </option>
            ))}
          </Select>
        </label>
        {catalogue.data && audio.length === 0 && <p className="text-xs text-ink-muted">{t("appsAdmin.settings.noAudio")}</p>}
        {catalogue.error && <ErrorNote>{catalogue.error.message}</ErrorNote>}
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={value.pages} onChange={(event) => change({ pages: event.target.checked })} />
          {t("appsAdmin.settings.pages")}
        </label>
        <p className="text-xs text-ink-muted">{t("appsAdmin.settings.pagesHelp")}</p>
        <Button size="sm" tone="primary" type="submit">
          {t("appsAdmin.save")}
        </Button>
        {saved && <p className="text-xs text-ink-muted">{t("appsAdmin.saved")}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

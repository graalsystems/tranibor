// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, Field, Select } from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

/** What a discussion can be about, as people say it (never `work_item`). */
export const SCOPE_LABELS = [
  { key: "organisation", label: "assistants.defaults.organisation" },
  { key: "project", label: "assistants.defaults.project" },
  { key: "work_item", label: "assistants.defaults.workItem" },
] as const;

type Choice = Record<(typeof SCOPE_LABELS)[number]["key"], string>;

/** The assistant that answers each kind of discussion (administrators); empty: the first one the person may use. */
export function AssistantDefaults({
  org,
  installations,
}: {
  org: string;
  installations: {
    slug: string;
    display_name?: string | null;
    assistant_name: string;
  }[];
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const saved = useQuery({
    queryKey: ["assistant-defaults", org],
    queryFn: () => assistantsApi.defaults(org),
  });
  const [edit, setEdit] = useState<Partial<Choice>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const value = (key: keyof Choice) => edit[key] ?? saved.data?.[key] ?? "";

  async function save() {
    setError(null);
    setBusy(true);
    try {
      const body = Object.fromEntries(
        SCOPE_LABELS.map(({ key }) => [key, value(key) || null]),
      );
      await assistantsApi.setDefaults(org, body);
      setEdit({});
      await client.invalidateQueries({ queryKey: ["assistant-defaults", org] });
      await client.invalidateQueries({ queryKey: ["my-assistants"] });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.defaults.notSaved"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card
      title={t("assistants.defaults.title")}
      eyebrow={t("assistants.install.eyebrow")}
    >
      <div className="space-y-4">
        <div className="grid gap-3 md:grid-cols-3">
          {SCOPE_LABELS.map(({ key, label }) => (
            <Field key={key} label={t(label)}>
              {(props) => (
                <Select
                  {...props}
                  value={value(key)}
                  onChange={(e) => setEdit({ ...edit, [key]: e.target.value })}
                >
                  <option value="">{t("assistants.defaults.first")}</option>
                  {installations.map((a) => (
                    <option key={a.slug} value={a.slug}>
                      {a.display_name ?? a.assistant_name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          ))}
        </div>
        {error && <ErrorNote>{error}</ErrorNote>}
        <Button
          tone="primary"
          disabled={busy || Object.keys(edit).length === 0}
          onClick={() => void save()}
        >
          {t("assistants.common.save")}
        </Button>
      </div>
    </Card>
  );
}

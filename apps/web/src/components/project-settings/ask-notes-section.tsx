// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { SettingsSection } from "@/components/project-settings/section";
import { Button, Card, ErrorNote, Field, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { ProjectDto } from "@/lib/types";

/** The longest note the API accepts (`ASSISTANT_NOTES_MAX`). */
export const ASK_NOTES_MAX = 4000;

/**
 * The notes the project's owners write for Ask (S63-66): markdown, read by every discussion about the
 * project as background data. Everyone who reads the project sees them; the project's owners edit them
 * (the API holds that line, the screen only says it).
 */
export function AskNotesSection({ slug }: { slug: string }) {
  const { t } = useMessages();
  const { org, me } = useSession();
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  // An organisation administrator, or this project's owner: they hold `project:write` here.
  const canWrite = (me?.memberships ?? []).some(
    (m) =>
      m.org === org &&
      ((!m.project_slug && m.role === "org_admin") ||
        (m.project_slug === slug && m.role === "project_owner")),
  );
  return (
    <SettingsSection
      id="ask-notes"
      title={t("askNotes.title")}
      lead={t("askNotes.lead")}
    >
      {project.error && <ErrorNote>{String(project.error)}</ErrorNote>}
      {project.data && (
        <NotesForm
          key={project.data.id}
          slug={slug}
          project={project.data}
          canWrite={canWrite}
        />
      )}
    </SettingsSection>
  );
}

function NotesForm({
  slug,
  project,
  canWrite,
}: {
  slug: string;
  project: ProjectDto;
  canWrite: boolean;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [text, setText] = useState(project.assistant_notes ?? "");
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const tooLong = text.length > ASK_NOTES_MAX;
  async function save() {
    setPending(true);
    setError(null);
    setSaved(false);
    try {
      const written = await api.updateProject(slug, {
        assistant_notes: text.trim(),
      });
      setText(written.assistant_notes ?? "");
      setSaved(true);
      await client.invalidateQueries({ queryKey: ["project", slug] });
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("project.askNotes.refused"),
      );
    } finally {
      setPending(false);
    }
  }
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (canWrite && !tooLong) void save();
      }}
    >
      <Card title={t("askNotes.title")}>
        <Field
          label={t("askNotes.label")}
          hint={
            canWrite
              ? t("askNotes.hint", { max: ASK_NOTES_MAX })
              : t("askNotes.ownersOnly")
          }
          error={
            tooLong
              ? t("askNotes.counter", {
                  count: text.length,
                  max: ASK_NOTES_MAX,
                })
              : undefined
          }
        >
          {(p) => (
            <Textarea
              {...p}
              rows={8}
              value={text}
              readOnly={!canWrite}
              placeholder={canWrite ? undefined : t("askNotes.none")}
              onChange={(e) => {
                setText(e.target.value);
                setSaved(false);
              }}
            />
          )}
        </Field>
        {canWrite && (
          <div className="mt-3 flex flex-wrap items-center justify-end gap-3">
            <span className="text-xs text-ink-muted">
              {t("askNotes.counter", {
                count: text.length,
                max: ASK_NOTES_MAX,
              })}
            </span>
            {saved && (
              <p className="text-sm text-ok" role="status">
                {t("askNotes.saved")}
              </p>
            )}
            {error && <ErrorNote>{error}</ErrorNote>}
            <Button tone="primary" type="submit" disabled={pending || tooLong}>
              {t("askNotes.save")}
            </Button>
          </div>
        )}
      </Card>
    </form>
  );
}

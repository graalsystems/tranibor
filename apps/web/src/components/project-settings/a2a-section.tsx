// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { SettingsSection } from "@/components/project-settings/section";
import { Button, Card, ErrorNote, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";
import {
  A2A_MAX_FILE_BYTES_CEILING,
  A2A_MAX_FILE_BYTES_DEFAULT,
  a2aFileLimit,
  formatMiB,
} from "@/lib/integrations";
import { useProjectConfigPatch } from "@/lib/project-config";
import type { ProjectDto } from "@/lib/types";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

const MIB = 1024 * 1024;

/** What an outside agent may send this project's skills over A2A: the files of one message. */
export function A2aSection({ slug }: { slug: string }) {
  const { t } = useMessages();
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  return (
    <SettingsSection
      id="a2a"
      title={t("project.a2a.title")}
      lead={t("project.a2a.lead")}
    >
      {project.data && (
        <FileLimitForm
          key={project.data.id}
          slug={slug}
          project={project.data}
        />
      )}
    </SettingsSection>
  );
}

/** The limit in MiB as typed, or a reason it cannot be saved. */
export function parseMiB(
  text: string,
  t: Translate = english,
): { bytes: number } | { error: string } {
  const value = Number(text.trim().replace(",", "."));
  if (!text.trim() || !Number.isFinite(value) || value <= 0)
    return { error: t("project.a2a.positive") };
  const bytes = Math.round(value * MIB);
  if (bytes > A2A_MAX_FILE_BYTES_CEILING)
    return {
      error: t("project.a2a.atMost", {
        limit: formatMiB(A2A_MAX_FILE_BYTES_CEILING),
      }),
    };
  return { bytes };
}

function FileLimitForm({
  slug,
  project,
}: {
  slug: string;
  project: ProjectDto;
}) {
  const { t } = useMessages();
  const current = a2aFileLimit(project.config);
  const { patch, pending, message, error } = useProjectConfigPatch(slug);
  const [text, setText] = useState(String(current / MIB));
  const parsed = parseMiB(text, t);
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (!("bytes" in parsed)) return;
        const bytes = parsed.bytes;
        void patch(
          (latest) => ({
            // The default is not written down: a project that never chose follows it.
            a2a:
              bytes === A2A_MAX_FILE_BYTES_DEFAULT
                ? undefined
                : { ...latest.a2a, max_file_bytes: bytes },
          }),
          { saved: t("project.a2a.saved") },
        );
      }}
    >
      <Card title={t("project.a2a.card")}>
        <Field
          label={t("project.a2a.label")}
          hint={t("project.a2a.hint", {
            default: formatMiB(A2A_MAX_FILE_BYTES_DEFAULT),
            ceiling: formatMiB(A2A_MAX_FILE_BYTES_CEILING),
          })}
          error={"error" in parsed ? parsed.error : undefined}
        >
          {(p) => (
            <Input
              {...p}
              inputMode="decimal"
              value={text}
              data-testid="a2a-max-file-mib"
              onChange={(e) => setText(e.target.value)}
            />
          )}
        </Field>
        <div className="mt-3 flex flex-wrap items-center justify-end gap-3">
          {message && (
            <p className="text-sm text-ok" role="status">
              {message}
            </p>
          )}
          {error && <ErrorNote>{error}</ErrorNote>}
          <Button
            tone="primary"
            type="submit"
            disabled={pending || "error" in parsed}
          >
            {t("project.a2a.save")}
          </Button>
        </div>
      </Card>
    </form>
  );
}

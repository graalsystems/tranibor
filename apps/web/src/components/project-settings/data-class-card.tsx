// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { DataClassSelect } from "@/components/data-class-field";
import { Button, Card, ErrorNote, Field } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useProjectConfigPatch, type ProjectConfigValue } from "@/lib/project-config";
import type { DataClass } from "@/lib/types";

/**
 * A project's data class is a floor (ADR 0351 §2): nothing in it runs below. Its owner raises it freely; lowering
 * or clearing it is an organisation administrator's, and the API's refusal is shown as it is worded.
 */
export function ProjectDataClass({ slug, config }: { slug: string; config: ProjectConfigValue }) {
  const { t } = useMessages();
  const saving = useProjectConfigPatch(slug);
  const stored = (config.data_class ?? null) as DataClass | null;
  const [draft, setDraft] = useState<DataClass | null>(stored);
  return (
    <Card title={t("partsB.dataClassField.projectLabel")}>
      <div className="space-y-2" data-testid="project-data-class">
        <Field label={t("partsB.dataClassField.projectLabel")} hint={t("partsB.dataClassField.projectHint")}>
          {(props) => (
            <DataClassSelect {...props} value={draft} unset={t("partsB.dataClassField.projectNone")} onChange={setDraft} />
          )}
        </Field>
        <Button
          size="sm"
          tone="primary"
          disabled={saving.pending || draft === stored}
          onClick={() => void saving.patch({ data_class: draft ?? undefined }, { saved: t("partsB.dataClassField.saved") })}
        >
          {t("partsB.dataClassField.save")}
        </Button>
        {saving.message && (
          <p role="status" className="text-xs text-ink-muted">
            {saving.message}
          </p>
        )}
        {saving.error && <ErrorNote>{saving.error}</ErrorNote>}
      </div>
    </Card>
  );
}

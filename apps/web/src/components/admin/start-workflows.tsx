// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, Code, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Org } from "@/lib/types";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

/** Who a discussion may propose to start a workflow for. */
export type StartWorkflows = NonNullable<Org["start_workflows"]>;

const OPTIONS: { value: StartWorkflows; label: MessageKey }[] = [
  { value: "person", label: "admin.startWorkflows.option.person" },
  { value: "bound", label: "admin.startWorkflows.option.bound" },
];

/** What each choice means for a discussion. */
export function startWorkflowsMeaning(
  choice: StartWorkflows,
  t: Translate = english,
): string {
  if (choice === "bound") return t("admin.startWorkflows.meaning.bound");
  return t("admin.startWorkflows.meaning.person");
}

/**
 * Who a discussion may propose to start a workflow for (S63-60, ADR 0158 amended): the person's own rights
 * (the default) or only the needs bound to a workflow. Its administrator saves it with `PATCH /orgs/{org}`
 * (`start_workflows`); anyone else reads it.
 */
export function OrgStartWorkflowsCard({
  org,
  canEdit,
}: {
  org: string;
  canEdit: boolean;
}) {
  const { orgs } = useSession();
  const client = useQueryClient();
  const { t } = useMessages();
  const stored: StartWorkflows =
    (orgs ?? []).find((o) => o.slug === org)?.start_workflows ?? "person";
  const [picked, setPicked] = useState<StartWorkflows | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const choice = picked ?? stored;

  async function save() {
    setError(null);
    setSaved(false);
    try {
      await api.updateOrg(org, { start_workflows: choice });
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
    <Card title={t("admin.startWorkflows.title")}>
      <form
        className="space-y-3 text-sm"
        data-testid="org-start-workflows"
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit) void save();
        }}
      >
        <p className="text-ink-muted">
          {t("admin.startWorkflows.intro")}{" "}
          <Code>metadata.requestable: false</Code>.
        </p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("admin.startWorkflows.label")}
            </span>
            <Select
              value={choice}
              disabled={!canEdit}
              onChange={(event) => {
                setPicked(event.target.value === "bound" ? "bound" : "person");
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
              {t("admin.startWorkflows.save")}
            </Button>
          )}
        </div>
        <p
          className="text-xs text-ink-muted"
          data-testid="org-start-workflows-meaning"
        >
          {startWorkflowsMeaning(choice, t)}
        </p>
        {!canEdit && (
          <p className="text-xs text-ink-muted">
            {t("admin.common.onlyOrgAdmin")}
          </p>
        )}
        {saved && (
          <p className="text-xs text-ink-muted">
            {t("admin.startWorkflows.saved")}
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

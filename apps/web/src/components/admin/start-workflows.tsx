// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, Code, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { Org } from "@/lib/types";

/** Who a discussion may propose to start a workflow for. */
export type StartWorkflows = NonNullable<Org["start_workflows"]>;

const OPTIONS: { value: StartWorkflows; label: string }[] = [
  { value: "person", label: "Anyone who may start the workflow" },
  { value: "bound", label: "Only through a bound need" },
];

/** What each choice means for a discussion. */
export function startWorkflowsMeaning(choice: StartWorkflows): string {
  if (choice === "bound") {
    return "A discussion proposes a launch only through a need an administrator bound to a workflow.";
  }
  return "A discussion may propose any workflow its person may start in the project, unless the workflow hides itself from proposals. The person still confirms each launch.";
}

/**
 * Who a discussion may propose to start a workflow for (S63-60, ADR 0158 amended): the person's own rights
 * (the default) or only the needs bound to a workflow. Its administrator saves it with `PATCH /orgs/{org}`
 * (`start_workflows`); anyone else reads it.
 */
export function OrgStartWorkflowsCard({ org, canEdit }: { org: string; canEdit: boolean }) {
  const { orgs } = useSession();
  const client = useQueryClient();
  const stored: StartWorkflows = (orgs ?? []).find((o) => o.slug === org)?.start_workflows ?? "person";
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
      setError(cause instanceof Error ? cause.message : "refused");
    }
  }

  return (
    <Card title="Starting workflows from a discussion">
      <form
        className="space-y-3 text-sm"
        data-testid="org-start-workflows"
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit) void save();
        }}
      >
        <p className="text-ink-muted">
          Whether a discussion may propose to start a work item on its own, or only through the needs bound to a
          workflow. A workflow can hide itself from proposals with <Code>metadata.requestable: false</Code>.
        </p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">Who a discussion may start for</span>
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
                  {option.label}
                </option>
              ))}
            </Select>
          </label>
          {canEdit && (
            <Button size="sm" tone="primary" type="submit" disabled={choice === stored}>
              Save starting workflows
            </Button>
          )}
        </div>
        <p className="text-xs text-ink-muted" data-testid="org-start-workflows-meaning">
          {startWorkflowsMeaning(choice)}
        </p>
        {!canEdit && <p className="text-xs text-ink-muted">Only an organisation administrator changes this setting.</p>}
        {saved && <p className="text-xs text-ink-muted">Starting workflows saved</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

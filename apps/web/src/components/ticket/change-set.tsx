// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { Alert, Badge, type Tone } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { repositoryNames } from "@/lib/repositories";
import type { WorkItemDto } from "@/lib/types";

type ChangeSetItem = Pick<WorkItemDto, "change_set" | "change_set_state">;

const MEMBER_TONE: Record<"open" | "merged" | "closed", Tone> = {
  open: "running",
  merged: "succeeded",
  closed: "neutral",
};

/**
 * The repositories a ticket works on (ADR 0275 §10), as facts: "All N repositories", or their names when the
 * ticket was narrowed. A project with one repository says nothing. Nobody picks a repository here:
 * narrowing stays an API or field gesture.
 */
export function ScopeFacts({
  slug,
  item,
}: {
  slug: string;
  item: Pick<WorkItemDto, "workspaces">;
}) {
  const { t } = useMessages();
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const scope = item.workspaces ?? [];
  const total = repositoryNames(project.data?.config).length;
  if (scope.length === 0 || total < 2) return null;
  const narrowed = scope.length < total;
  return (
    <>
      <dt className="text-ink-muted">{t("workflow.scope.label")}</dt>
      <dd className="min-w-0" data-testid="ticket-scope">
        {narrowed ? (
          <span className="font-mono">{scope.join(", ")}</span>
        ) : (
          t("workflow.scope.all", { count: scope.length })
        )}
      </dd>
    </>
  );
}

/**
 * The change requests a ticket proposes (a `dt` and its `dd`): one per repository it changed, and the
 * set's state as a whole.
 */
export function ChangeSet({ item }: { item: ChangeSetItem }) {
  const { t } = useMessages();
  const titleId = useId();
  const members = item.change_set ?? [];
  if (members.length === 0) return null;
  return (
    <>
      <dt className="text-ink-muted" id={titleId}>
        {t("workflow.changeSet.title")}
      </dt>
      <dd className="min-w-0" data-testid="ticket-change-set">
        {item.change_set_state === "partially_merged" && (
          <Alert
            tone="warn"
            title={t("workflow.changeSet.partial.title")}
            className="mb-2"
          >
            {t("workflow.changeSet.partial.body")}
          </Alert>
        )}
        <ul aria-labelledby={titleId} className="space-y-1">
          {members.map((member) => (
            <li
              key={member.workspace}
              className="flex min-w-0 items-center gap-2"
            >
              <span className="font-mono">{member.workspace}</span>
              <a
                href={member.url}
                target="_blank"
                rel="noreferrer"
                className="min-w-0 truncate"
                aria-label={t("workflow.changeSet.open", {
                  workspace: member.workspace,
                  ref: member.ref,
                })}
              >
                {member.ref}
              </a>
              <Badge tone={MEMBER_TONE[member.state]}>
                {t(`workflow.changeSet.state.${member.state}`)}
              </Badge>
            </li>
          ))}
        </ul>
      </dd>
    </>
  );
}

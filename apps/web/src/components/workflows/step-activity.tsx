// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { LEGENDE } from "@/components/ui";
import { withNode } from "@/components/workflows/decision-calibration";
import { api } from "@/lib/api";
import { usd } from "@/lib/format";
import { translate, useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import type { WorkflowActivity } from "@/lib/types";

const english: Translate = (key, values) => translate("en", key, values);

/** A workflow's activity (S47-39): absent while it loads, and against an API without the endpoint. */
export function useWorkflowActivity(slug: string, name: string | undefined) {
  return useQuery({
    queryKey: ["workflow-activity", slug, name],
    queryFn: () => api.workflowActivity(slug, name!),
    enabled: Boolean(name),
    retry: false,
    staleTime: 60_000,
  });
}

/** How many open work items wait in each state, for the map's labels. */
export function openItemsByState(
  activity: WorkflowActivity | undefined,
): Map<string, number> {
  return new Map((activity?.states ?? []).map((s) => [s.state, s.open_items]));
}

/** A wait in words: "40 min", "5 h", "3 d". */
export function waitInWords(
  since: string,
  now: number = Date.now(),
  t: Translate = english,
): string {
  const minutes = Math.max(0, Math.round((now - Date.parse(since)) / 60_000));
  if (minutes < 60) return t("workflow.activity.minutes", { n: minutes });
  const hours = Math.round(minutes / 60);
  return hours < 48
    ? t("workflow.activity.hours", { n: hours })
    : t("workflow.activity.days", { n: Math.round(hours / 24) });
}

/**
 * How many open work items wait for a step — in the state it leaves — and for how long the
 * longest has (since it last entered that state); null when none waits.
 */
export function waitingSentence(
  activity: WorkflowActivity | undefined,
  state: string,
  display: string,
  now: number = Date.now(),
  t: Translate = english,
): string | null {
  const here = activity?.states?.find((s) => s.state === state);
  if (!here || here.open_items === 0) return null;
  const longest = here.waiting_since
    ? t("workflow.activity.longest", {
        wait: waitInWords(here.waiting_since, now, t),
      })
    : "";
  return t(
    here.open_items > 1
      ? "workflow.activity.waitingMany"
      : "workflow.activity.waitingOne",
    {
      count: here.open_items,
      state: display,
      longest,
    },
  );
}

/** What a step's runs did over the period, in one line; null when it never ran. */
export function stepActivitySentence(
  activity: WorkflowActivity | undefined,
  transition: string,
  t: Translate = english,
): string | null {
  const step = activity?.steps?.find((s) => s.transition === transition);
  if (!activity) return null;
  if (!step || step.runs === 0)
    return t("workflow.activity.noRun", { days: activity.days });
  const parts = [
    t(
      step.runs > 1
        ? "workflow.activity.runsMany"
        : "workflow.activity.runsOne",
      { count: step.runs },
    ),
    t("workflow.activity.succeeded", { count: step.succeeded }),
    step.failed ? t("workflow.activity.failed", { count: step.failed }) : null,
    usd(step.cost_usd),
    step.median_minutes != null
      ? t("workflow.activity.median", { minutes: step.median_minutes })
      : null,
  ].filter(Boolean);
  return t("workflow.activity.lastDays", {
    days: activity.days,
    parts: parts.join(" · "),
  });
}

/**
 * Who a person step waits for (ADR 0044): the members carrying its group, and which of them may answer
 * in this project. A group nobody carries is said plainly — the step then waits for an organisation
 * administrator. Silent when the reader may not list members (403) or the API predates the endpoint.
 */
export function GroupMembersLine({
  projectSlug,
  group,
}: {
  projectSlug: string;
  group: string;
}) {
  const { t } = useMessages();
  const lu = useQuery({
    queryKey: ["group-members", projectSlug, group],
    queryFn: () => api.groupMembers(projectSlug, group),
    retry: false,
    staleTime: 60_000,
  });
  if (!lu.data) return null;
  const members = lu.data.members ?? [];
  const deciders = members.filter((m) => m.can_decide);
  return (
    <div
      className="grid grid-cols-[auto_1fr] gap-x-4 text-xs"
      data-testid="group-members"
    >
      <span className={LEGENDE}>{t("workflow.activity.inGroup")}</span>
      {members.length === 0 ? (
        <span className="text-retrying-ink">
          {withNode(
            t("workflow.activity.nobodyCarries"),
            "group",
            <code>{group}</code>,
          )}
        </span>
      ) : (
        <span>
          {members.map((m, index) => (
            <span key={m.email}>
              {index > 0 && ", "}
              <span
                className={
                  m.can_decide ? "text-ink" : "text-ink-muted line-through"
                }
                title={m.email}
              >
                {m.display_name || m.email}
              </span>
            </span>
          ))}
          {deciders.length < members.length && (
            <span className="text-ink-muted">
              {t("workflow.activity.struck")}
            </span>
          )}
          {deciders.length === 0 && (
            <span className="block text-retrying-ink">
              {t("workflow.activity.nobodyMay")}
            </span>
          )}
        </span>
      )}
    </div>
  );
}

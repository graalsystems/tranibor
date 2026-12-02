// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { Select } from "@/components/ui";
import { api } from "@/lib/api";
import {
  EVERYTHING,
  focusOfPath,
  isAbout,
  projectOfTicketPath,
  type Focus,
} from "@/lib/ask-focus";
import { useMessages } from "@/lib/i18n";
import type { Conversation } from "@/lib/assistants-api";

/** One thing the person can ask about from here. `aliases` are the other names of its subject (its id). */
export interface FocusChoice {
  value: string;
  label: string;
  focus: Focus;
  aliases: readonly string[];
}

/**
 * The focus choices of the page the person is on (S63-56): everything, the project, the ticket. The route
 * decides what is offered first, the person decides what is used. Labels come from the same queries as the
 * pages (`["project", slug]`, `["item", id]`), so nothing is fetched twice; nothing is fetched while `enabled`
 * is false.
 */
export function useFocusChoices(pathname: string, enabled: boolean): { choices: FocusChoice[]; route: FocusChoice } {
  const { t } = useMessages();
  const routeFocus = useMemo(() => focusOfPath(pathname), [pathname]);
  const projectSlug = routeFocus.kind === "project" ? routeFocus.ref : projectOfTicketPath(pathname);
  const itemId = routeFocus.kind === "work_item" ? routeFocus.ref : null;
  const project = useQuery({
    queryKey: ["project", projectSlug],
    queryFn: () => api.project(projectSlug as string),
    enabled: enabled && !!projectSlug,
  });
  const item = useQuery({
    queryKey: ["item", itemId],
    queryFn: () => api.workItem(itemId as string),
    enabled: enabled && !!itemId,
  });
  return useMemo(() => {
    const choices: FocusChoice[] = [
      { value: "organisation", label: t("ask.focusEverything"), focus: EVERYTHING, aliases: [] },
    ];
    if (projectSlug) {
      choices.push({
        value: "project",
        label: project.data?.name ?? projectSlug,
        focus: { kind: "project", ref: projectSlug },
        aliases: project.data?.id ? [project.data.id] : [],
      });
    }
    if (itemId) {
      choices.push({
        value: "work_item",
        label: item.data?.tracker_key ?? t("ask.focusThisTicket"),
        focus: { kind: "work_item", ref: itemId },
        aliases: item.data?.tracker_key ? [item.data.tracker_key] : [],
      });
    }
    const route = choices[choices.length - 1] as FocusChoice;
    return { choices, route };
  }, [item.data, itemId, project.data, projectSlug, t]);
}

/**
 * "About: REC-12": what the discussion is about, changeable at any time. It is a focus, not a fence: the
 * person's own rights are the only limit on what is read.
 */
export function FocusChip({
  conversation,
  choices,
  onChange,
  disabled = false,
}: {
  conversation: Conversation | undefined;
  choices: FocusChoice[];
  onChange: (choice: FocusChoice) => void;
  disabled?: boolean;
}) {
  const { t } = useMessages();
  const matched = conversation ? choices.find((c) => isAbout(conversation, c.focus, c.aliases)) : undefined;
  // A discussion opened from a list can be about something the page is not: it is shown as it is.
  const extra =
    conversation && !matched
      ? {
          label:
            conversation.scope_name ??
            (conversation.scope_kind === "work_item" ? t("ask.focusThisTicket") : t("ask.focusEverything")),
        }
      : null;
  return (
    <label className="flex min-w-0 items-center gap-2 text-sm text-ink-muted">
      <span className="shrink-0">{t("ask.focusLabel")}</span>
      <Select
        value={matched?.value ?? (extra ? "current" : "organisation")}
        disabled={disabled || !conversation}
        onChange={(event) => {
          const choice = choices.find((c) => c.value === event.target.value);
          if (choice) onChange(choice);
        }}
        className="min-w-0 text-ink"
        data-testid="ask-focus"
      >
        {choices.map((c) => (
          <option key={c.value} value={c.value}>
            {c.label}
          </option>
        ))}
        {extra && (
          <option value="current" disabled>
            {extra.label}
          </option>
        )}
      </Select>
    </label>
  );
}

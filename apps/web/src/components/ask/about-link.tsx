// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { api } from "@/lib/api";
import type { Conversation } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

/**
 * What a discussion is about, beside its title (S63-176): the project's name or the work item's key, linking to
 * its page. Nothing when it is about everything, or about something the person can no longer read (no
 * `scope_name`). It only says it: what a discussion is about does not change (ADR 0230).
 */
export function AboutLink({ conversation }: { conversation: Conversation | undefined }) {
  const { t } = useMessages();
  const { scope_kind: kind, scope_ref: ref, scope_name: name } = conversation ?? {};
  const project = useQuery({ queryKey: ["project", ref], queryFn: () => api.project(ref ?? ""), enabled: kind === "project" && !!ref && !!name });
  // The same read as the box's (`useFocusTicket`): the project of a work item, for its address.
  const item = useQuery({ queryKey: ["item", ref], queryFn: () => api.workItem(ref ?? ""), enabled: kind === "work_item" && !!ref && !!name });
  if (!name) return null;
  // A work item's `scope_name` is its key and its title.
  const label = kind === "work_item" ? name.split(" ", 1)[0]! : name;
  const href =
    kind === "project" ? project.data && `/p/${project.data.slug}` : item.data && `/p/${item.data.project_slug}/items/${label}`;
  return (
    <p className="ml-2 max-w-[45%] shrink-0 truncate text-sm text-ink-muted" title={name} data-testid="about">
      <span className="sr-only">{t("ask.focusLabel")} </span>
      {href ? (
        <Link href={href} className="text-ink-muted underline-offset-2 hover:text-ink hover:underline">
          {label}
        </Link>
      ) : (
        label
      )}
    </p>
  );
}

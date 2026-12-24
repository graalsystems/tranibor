// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { assistantsApi, type Conversation, type Suggestion } from "@/lib/assistants-api";
import { CATALOGUES, useMessages, type MessageKey } from "@/lib/i18n";

/** The sentence of a suggestion in the person's language, or null for a key this client does not know. */
export function suggestionText(t: (key: MessageKey, values?: Record<string, string | number>) => string, s: Suggestion): string | null {
  const key = `ask.suggest.${s.key}`;
  if (!(key in CATALOGUES.en)) return null;
  return t(key as MessageKey, s.params);
}

/**
 * The questions offered as chips (`GET /me/suggestions`, computed from state, no model call); choosing one
 * hands its sentence to `onChoose`, which puts it in the box without sending (ADR 0361 §3). Nothing is drawn while there is none, or when they could not be read.
 */
export function SuggestionChips({ items, disabled, onChoose }: { items: Suggestion[]; disabled?: boolean; onChoose: (text: string) => void }) {
  const { t } = useMessages();
  const chips = items.flatMap((s) => {
    const text = suggestionText(t, s);
    return text ? [{ key: `${s.key}:${JSON.stringify(s.params)}`, text }] : [];
  });
  if (chips.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-2" aria-label={t("ask.home.suggested")}>
      {chips.map((chip) => (
        <li key={chip.key}>
          <button
            type="button"
            disabled={disabled}
            onClick={() => onChoose(chip.text)}
            className="rounded-pill border border-line px-3 py-1.5 text-left text-sm text-ink hover:bg-surface-muted disabled:opacity-60 pointer-coarse:min-h-11"
          >
            {chip.text}
          </button>
        </li>
      ))}
    </ul>
  );
}

type Scope = Pick<Conversation, "scope_kind" | "scope_ref" | "org">;

/**
 * What an empty discussion is about, as `/me/suggestions` reads it: a ticket by its id, a project as
 * `org:project` (the discussion keeps the project's id, so its slug is read once), everything otherwise.
 * `undefined` while the project is still being read.
 */
function useAbout(scope: Scope | undefined, enabled: boolean): { about?: string } | undefined {
  const projectId = scope?.scope_kind === "project" ? (scope.scope_ref ?? null) : null;
  const project = useQuery({ queryKey: ["project", projectId], queryFn: () => api.project(projectId ?? ""), enabled: enabled && projectId !== null });
  if (!scope) return undefined;
  if (scope.scope_kind === "work_item" && scope.scope_ref) return { about: scope.scope_ref };
  if (projectId !== null) return project.data ? { about: `${project.data.org}:${project.data.slug}` } : undefined;
  return {};
}

/** The suggestions of an empty discussion, about what the discussion is about (S63-57). */
export function useDiscussionSuggestions(scope: Scope | undefined, enabled: boolean) {
  const about = useAbout(scope, enabled);
  const org = scope?.org ?? undefined;
  return useQuery({
    queryKey: ["me-suggestions", org ?? null, about?.about ?? null],
    queryFn: () => assistantsApi.suggestions({ ...about, ...(org ? { org } : {}) }),
    enabled: enabled && about !== undefined,
    staleTime: 60_000,
  });
}

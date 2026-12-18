// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The one way a form names a project, a group or a person: every such field of the console is one of these, so
 * each has the same suggestions, the same keyboard and the same words. `tests/web-pickers-guard.test.ts`
 * refuses a project, group or person field made by hand.
 *
 * A group or an e-mail the organisation does not list stays accepted as typed: the identity provider's groups
 * reach the platform by their members' sign-ins and no list holds them, and a step may name `{project}-leads`.
 * The list says so under what is typed, so that a typo is seen before it is saved. A project or a member's id
 * is only ever chosen.
 */

import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { peopleOf } from "@/components/members";
import {
  Combobox,
  MultiCombobox,
  type ComboboxOption,
  type ControlProps,
} from "@/components/pickers/combobox";
import { useAllProjects } from "@/lib/all-projects";
import { notArchived } from "@/lib/archived-projects";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useMemberPicker } from "@/lib/member-pages";

/** How long a search waits after a keystroke before it asks the server. */
export const PICKER_DEBOUNCE_MS = 150;

interface One extends ControlProps {
  org: string;
  value: string;
  onChange: (value: string) => void;
}
interface Many extends ControlProps {
  org: string;
  value: string[];
  onChange: (value: string[]) => void;
}

// ───────────────────────────── projects ─────────────────────────────

function useProjectOptions(org: string, only?: string[]) {
  const read = useAllProjects(org);
  const options = useMemo(() => {
    const option = (p: { slug: string; name: string }): ComboboxOption => ({
      value: p.slug,
      label: p.name || p.slug,
      detail: p.name && p.name !== p.slug ? p.slug : undefined,
    });
    // An archived project is not offered; an `only` list names its slugs itself, so those keep their labels.
    if (!only) return (read.data ?? []).filter(notArchived).map(option);
    const known = (read.data ?? []).map(option);
    return only.map((slug) => known.find((o) => o.value === slug) ?? { value: slug, label: slug });
  }, [read.data, only]);
  return { options, loading: read.isLoading, failed: read.isError };
}

/** One project, by its slug. `emptyLabel` words the answer "none" (the whole organisation, every project). */
export function ProjectPicker({
  org,
  only,
  ...props
}: One & {
  emptyLabel?: string;
  /** There is always a project: the field cannot be emptied. */
  always?: boolean;
  /** Only these slugs are offered. */
  only?: string[];
}) {
  return <Combobox {...props} {...useProjectOptions(org, only)} />;
}

/** Several projects, by their slugs. */
export function ProjectsPicker({ org, ...props }: Many) {
  return <MultiCombobox {...props} {...useProjectOptions(org)} />;
}

/**
 * The groups that projects declare in their own configuration (`config.groups`, ADR 0034), which entitle a
 * project to a connector's operation. They are not groups of people: the detail says which projects have each.
 */
export function ProjectGroupsPicker({ org, ...props }: Many) {
  const { t } = useMessages();
  const read = useAllProjects(org);
  const options = useMemo(() => {
    const holders = new Map<string, string[]>();
    for (const project of read.data ?? []) {
      const groups = (project.config as { groups?: unknown } | undefined)?.groups;
      for (const group of Array.isArray(groups) ? groups.map(String) : [])
        holders.set(group, [...(holders.get(group) ?? []), project.name || project.slug]);
    }
    return [...holders]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([group, projects]) => ({ value: group, label: group, detail: projects.join(", ") }));
  }, [read.data]);
  return (
    <MultiCombobox
      {...props}
      options={options}
      loading={read.isLoading}
      failed={read.isError}
      free
      unknownHint={read.data ? t("partsA.picker.noProjectHasGroup") : undefined}
      emptyHint={t("partsA.picker.noProjectGroup")}
    />
  );
}

// ───────────────────────────── groups of people ─────────────────────────────

function useGroupOptions(org: string, extra?: ComboboxOption[]) {
  const { t } = useMessages();
  const read = useQuery({
    queryKey: ["org-groups", org],
    queryFn: () => api.orgGroups(org),
    enabled: !!org,
    retry: false,
  });
  const options = useMemo(
    () => [
      ...(extra ?? []),
      ...(read.data?.items ?? []).map((g) => ({
        value: g.slug,
        label: g.name || g.slug,
        detail: g.name && g.name !== g.slug ? g.slug : undefined,
      })),
    ],
    [read.data, extra],
  );
  return {
    options,
    loading: read.isLoading,
    failed: read.isError,
    free: true,
    unknownHint: read.data ? t("partsA.picker.unknownGroup") : undefined,
    emptyHint: t("partsA.picker.noGroup"),
  };
}

/** One group of people, by its slug. */
export function GroupPicker({ org, ...props }: One) {
  return <Combobox {...props} {...useGroupOptions(org)} />;
}

/** Several groups of people. `extra` adds what a field accepts besides a group (`@members`). */
export function GroupsPicker({ org, extra, ...props }: Many & { extra?: ComboboxOption[] }) {
  return <MultiCombobox {...props} {...useGroupOptions(org, extra)} />;
}

// ───────────────────────────── people ─────────────────────────────

/** The members that match what is typed: the server searches (ADR 0206), the browser never loads them all. */
function useMemberOptions(org: string, by: "email" | "user_id", except?: string[]) {
  const [typed, setTyped] = useState("");
  const [asked, setAsked] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setAsked(typed.trim()), PICKER_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [typed]);
  const read = useMemberPicker(org, asked, !!org);
  const options = useMemo(
    () =>
      peopleOf(read.rows)
        .filter((p) => (by === "email" ? p.email.includes("@") : p.userId) && !except?.includes(p.userId))
        .map((p) => {
          const name = p.displayName && p.displayName !== p.email ? p.displayName : null;
          return {
            value: by === "email" ? p.email : p.userId,
            label: name ?? p.email,
            detail: name ? p.email : undefined,
          };
        }),
    [read.rows, by, except],
  );
  return { options, loading: read.isLoading, failed: read.isError, more: read.hasMore, onSearch: setTyped };
}

/**
 * One member of the organisation, by e-mail or by id. With `free`, an address that is nobody's yet is accepted
 * as typed (an invitation, a share); it only goes with `by="email"`.
 */
export function MemberPicker({
  org,
  by,
  except,
  free,
  emptyLabel,
  ...props
}: One & {
  by: "email" | "user_id";
  /** User ids left out of the list: who is already in. */
  except?: string[];
  free?: boolean;
  emptyLabel?: string;
}) {
  const { t } = useMessages();
  return (
    <Combobox
      {...props}
      {...useMemberOptions(org, by, except)}
      emptyLabel={emptyLabel}
      free={free}
      unknownHint={t("partsA.picker.unknownMember")}
    />
  );
}

/** Several addresses: the members' are suggested, any other (a list, a shared mailbox) is typed. */
export function EmailsPicker({ org, ...props }: Many) {
  const { t } = useMessages();
  return (
    <MultiCombobox
      {...props}
      {...useMemberOptions(org, "email")}
      free
      unknownHint={t("partsA.picker.unknownMember")}
    />
  );
}

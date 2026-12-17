// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Crosshair } from "lucide-react";
import { Select } from "@/components/ui";
import { api } from "@/lib/api";
import { notArchived } from "@/lib/archived-projects";
import { EVERYTHING, type Focus } from "@/lib/ask-focus";
import { useMessages } from "@/lib/i18n";

/** The chip's choices: everything, or one of the projects the person has. */
export const EVERYTHING_VALUE = "";

/** What the home's question is about, chosen in the box (a focus, not a fence: ADR 0230). */
export function focusOfChoice(value: string): Focus {
  return value === EVERYTHING_VALUE
    ? EVERYTHING
    : { kind: "project", ref: value };
}

/**
 * A compact native select inside the composer: "Everything" or a project. Native, so it is keyboard and
 * screen-reader friendly for free; the label says what it is for, the icon is decoration. It is a control like
 * the effort beside it, not a pill (ADR 0210): it keeps the controls' corners, square under a square theme.
 */
export function ScopeChip({
  org,
  value,
  onChange,
  disabled,
}: {
  org: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  const { t } = useMessages();
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const items = (projects.data?.items ?? []).filter(notArchived);
  return (
    <label
      className="flex shrink-0 items-center gap-1 text-xs text-ink-muted"
      data-testid="scope-chip"
    >
      <Crosshair size={16} aria-hidden className="shrink-0" />
      <span className="sr-only">{t("home.scope.label")}</span>
      <Select
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        className="h-7 w-auto min-w-28 max-w-44 truncate py-0 pl-2.5 text-xs pointer-coarse:min-h-11"
      >
        <option value={EVERYTHING_VALUE}>{t("home.scope.everything")}</option>
        {items.map((project) => (
          <option key={project.id} value={project.slug}>
            {project.name}
          </option>
        ))}
      </Select>
    </label>
  );
}

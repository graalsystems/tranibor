// SPDX-License-Identifier: Apache-2.0
"use client";

import { Input } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/** From this many projects on, a panel that lists projects offers a filter. */
export const FILTER_FROM = 6;

/**
 * The filter of a panel that lists projects (a connector type's, an installed connector's): shown only
 * when the list is long enough to need one, so a panel of three projects stays three lines.
 */
export function ProjectFilter({
  total,
  value,
  onChange,
}: {
  total: number;
  value: string;
  onChange: (value: string) => void;
}) {
  const { t } = useMessages();
  if (total < FILTER_FROM) return null;
  return (
    <label className="block space-y-1">
      <span className="text-xs text-ink-muted">
        {t("assistants.catalogue.filterProjects")}
      </span>
      <Input
        type="search"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="w-full"
      />
    </label>
  );
}

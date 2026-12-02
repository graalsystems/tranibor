// SPDX-License-Identifier: Apache-2.0
"use client";

import { Badge } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/**
 * The mark of a row a demonstration history import wrote (ADR 0216): a work item, a run, a finding, a
 * request in the inbox. The API serves the flag; wherever such a row is listed or opened, the console
 * says so, so a demonstration is never read as lived. Nothing when the row is not imported.
 */
export function ImportedBadge({
  imported,
  className,
}: {
  imported?: boolean | null;
  className?: string;
}) {
  const { t } = useMessages();
  if (!imported) return null;
  return (
    <Badge
      tone="neutral"
      title={t("partsA.imported.title")}
      data-testid="imported-badge"
      className={className}
    >
      {t("partsA.imported.label")}
    </Badge>
  );
}

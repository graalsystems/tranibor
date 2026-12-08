// SPDX-License-Identifier: Apache-2.0
"use client";

import { ErrorNote } from "@/components/ui";
import type { BulkOutcome } from "@/lib/bulk";
import { useMessages } from "@/lib/i18n";

/** What a bulk gesture did (ADR 0265 §3): how many rows it acted on, and each refusal with its reason. */
export function BulkOutcomeNote({
  outcome,
  testId,
}: {
  outcome: BulkOutcome;
  testId?: string;
}) {
  const { t } = useMessages();
  return (
    <div role="status" className="space-y-1 text-sm" data-testid={testId}>
      <p>{t("dataTable.bulkDone", { n: outcome.done })}</p>
      {outcome.refused.map((one) => (
        <ErrorNote key={one.key}>
          {t("dataTable.bulkRefused", { key: one.key, reason: one.reason })}
        </ErrorNote>
      ))}
    </div>
  );
}

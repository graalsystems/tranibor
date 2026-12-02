// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";

/**
 * Re-import the project memory (S47-17): the project's memory ingestion reads its sources again now,
 * instead of at its next cycle. The API answers 202 with no body: the import is scheduled, not done,
 * so what the gesture can say is when it was scheduled; the facts it finds reach the memory as the
 * ingestion runs. The page shows it only to those who may write the project's memory.
 */
export function MemoryReimport({ slug }: { slug: string }) {
  const { t } = useMessages();
  const [scheduledAt, setScheduledAt] = useState<string | null>(null);
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <ConfirmedGesture
        question={t("partsB.memoryReimport.question")}
        confirmer={t("partsB.memoryReimport.confirm")}
        ton="accent"
        action={() => api.reimportMemory(slug)}
        onDone={() => setScheduledAt(new Date().toISOString())}
      >
        {t("partsB.memoryReimport.gesture")}
      </ConfirmedGesture>
      {scheduledAt && (
        <p role="status" className="text-xs text-ink-muted">
          {t("partsB.memoryReimport.scheduled", {
            when: shortDate(scheduledAt),
          })}
        </p>
      )}
    </div>
  );
}

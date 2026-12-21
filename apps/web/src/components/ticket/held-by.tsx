// SPDX-License-Identifier: Apache-2.0
"use client";

import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { WorkItemDto } from "@/lib/types";

/**
 * The work item is held by a person's code session (ADR 0344 point 7): they work on it in their own coding CLI
 * and the platform has paused it meanwhile. The item says so itself (`held_by`), with no second call.
 */
export function HeldByNote({ heldBy }: { heldBy?: WorkItemDto["held_by"] }) {
  const { t } = useMessages();
  if (!heldBy) return null;
  return (
    <p
      data-testid="held-by"
      className="border border-line border-l-4 border-l-waiting p-3 text-sm"
    >
      <strong>
        {t("project.item.heldBy", {
          person: heldBy.user_display ?? t("project.item.heldByUnknown"),
          when: shortDate(heldBy.since),
        })}
      </strong>{" "}
      {t("project.item.heldByWhy")}
    </p>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { PendingMigration } from "@/lib/types";

/**
 * A change of workflow sent while the work item was paused (ADR 0308 §6): its interpreter applies it at the
 * resume. Before, a `migrate` answered 202 and nothing on the ticket said it waited; the note stays until the
 * interpreter applies or refuses it, and the API stops sending it.
 */
export function PendingMigrationNote({ pending }: { pending?: PendingMigration | null }) {
  const { t } = useMessages();
  if (!pending) return null;
  const workflow = pending.version ? `${pending.workflow} v${pending.version}` : pending.workflow;
  return (
    <p
      data-testid="pending-migration"
      className="border border-line border-l-4 border-l-waiting p-3 text-sm"
    >
      {t("project.item.pendingMigration", {
        workflow,
        by: pending.by ?? "—",
        when: relative(pending.at),
      })}
    </p>
  );
}

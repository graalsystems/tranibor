// SPDX-License-Identifier: Apache-2.0
"use client";

import { Badge, type Tone } from "@/components/ui";
import { outcomeOf, type AuditEntry } from "@/lib/audit";
import { useMessages } from "@/lib/i18n";

/** What the entry says came of the gesture (inferred, see `outcomeOf`), or a dash when it does not say. */
export function OutcomeBadge({ entry }: { entry: Pick<AuditEntry, "action" | "payload"> }) {
  const { t } = useMessages();
  const outcome = outcomeOf(entry);
  if (!outcome) return <span className="text-ink-muted">—</span>;
  if (outcome === "ok") return <Badge tone="succeeded">{t("admin.audit.outcome.ok")}</Badge>;
  if (outcome === "failed") return <Badge tone="failed">{t("admin.audit.outcome.failed")}</Badge>;
  if (outcome === "refused") return <Badge tone="warn">{t("admin.audit.outcome.refused")}</Badge>;
  const tone: Tone = "info";
  return <Badge tone={tone}>{outcome.slice("decided:".length)}</Badge>;
}

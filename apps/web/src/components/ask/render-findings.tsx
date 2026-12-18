// SPDX-License-Identifier: Apache-2.0
"use client";

import type { RenderCheck, RenderCheckFinding } from "@tranibor/contracts/schemas";
import { Badge } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";

/** What a finding is, in a word: the kinds the check reports (`render-check.schema.json`). */
const KIND: Record<RenderCheckFinding["kind"], MessageKey> = {
  script_error: "ask.renderCheck.kind.script_error",
  policy_refusal: "ask.renderCheck.kind.policy_refusal",
  overflow: "ask.renderCheck.kind.overflow",
  empty_chart: "ask.renderCheck.kind.empty_chart",
  low_contrast: "ask.renderCheck.kind.low_contrast",
  overlap: "ask.renderCheck.kind.overlap",
  render_failed: "ask.renderCheck.kind.render_failed",
};

/**
 * What the platform saw when it opened the version before delivering it (ADR 0309 §6, S97-04): nothing for a
 * version nothing checks, a mark when it passed or could not be opened, and each finding of one that failed.
 * A version that failed is delivered all the same: its findings are shown, never the version hidden. A finding's
 * message is the checker's, said as it said it.
 */
export function RenderFindings({ checks }: { checks: RenderCheck | null | undefined }) {
  const { t } = useMessages();
  if (!checks) return null;
  if (checks.status === "passed") {
    return (
      <Badge tone="ok" title={t("ask.renderCheck.passedWhy")}>
        {t("ask.renderCheck.passed")}
      </Badge>
    );
  }
  if (checks.status === "running") return <Badge tone="running">{t("ask.renderCheck.running")}</Badge>;
  if (checks.status === "not_checked") {
    return (
      <Badge tone="neutral" title={checks.reason ?? undefined}>
        {t("ask.renderCheck.notChecked")}
      </Badge>
    );
  }
  const findings = checks.findings ?? [];
  return (
    <section role="note" aria-label={t("ask.renderCheck.findings")} className="w-full rounded border border-line bg-surface-muted p-3 text-xs text-ink">
      <p className="font-medium">{t("ask.renderCheck.failed", { n: findings.length })}</p>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        {findings.map((finding, index) => (
          <li key={index}>
            <span className="font-medium">{t(KIND[finding.kind])}</span>
            {where(finding, t) && <span className="text-ink-muted"> ({where(finding, t)})</span>}: {finding.message}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Where a finding was seen: a mode and a width of a page, or a slide of an export; nothing when everywhere. */
function where(finding: RenderCheckFinding, t: (key: MessageKey, values?: Record<string, string | number>) => string): string {
  const parts: string[] = [];
  if (finding.mode) parts.push(t(finding.mode === "dark" ? "ask.renderCheck.dark" : "ask.renderCheck.light"));
  if (finding.width) parts.push(t("ask.renderCheck.width", { width: finding.width }));
  if (finding.slide) parts.push(t("ask.renderCheck.slide", { n: finding.slide }));
  return parts.join(", ");
}

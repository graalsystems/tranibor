// SPDX-License-Identifier: Apache-2.0
"use client";

import { Provenance } from "@/components/provenance";
import { Badge, Card } from "@/components/ui";
import type { ContextReduction } from "@/lib/context-reduction";
import { tokens } from "@/lib/format";
import { useMessages } from "@/lib/i18n";

/**
 * What the run did to its context (ADR 0055): which reduction it was given, what actually ran, and
 * what headroom says it saved. What ran is observed; the savings are headroom's own count, inferred,
 * and the cost card stays the gateway's.
 */
export function ContextReductionCard({
  reduction,
}: {
  reduction: ContextReduction | null;
}) {
  const { t } = useMessages();
  if (!reduction) return null;
  const { shellFilter, compression, savings } = reduction;
  return (
    <Card
      title={t("partsA.contextReduction.title")}
      action={<Provenance de="observed" />}
    >
      <ul className="space-y-2 text-sm" data-testid="context-reduction">
        {shellFilter && (
          <li data-testid="shell-filter">
            <span className="font-mono">{shellFilter.filter}</span>{" "}
            {t("partsA.contextReduction.onShellOutput")} ·{" "}
            {shellFilter.applied === true ? (
              <span>
                {t("partsA.contextReduction.appliedBy", {
                  backend: shellFilter.backend ?? "",
                })}
              </span>
            ) : shellFilter.applied === false ? (
              <Badge tone="warn">
                {t("partsA.contextReduction.notApplied", {
                  backend: shellFilter.backend ?? "",
                })}
              </Badge>
            ) : (
              <span className="text-ink-muted">
                {t("partsA.contextReduction.endedBeforeAgent")}
              </span>
            )}
          </li>
        )}
        {compression && (
          <li data-testid="compression">
            <span className="font-mono">headroom</span>{" "}
            {t("partsA.contextReduction.compression")} ·{" "}
            {compression.state === "ran" ? (
              <span>
                {t("partsA.contextReduction.ran")}
                {compression.version ? ` (${compression.version})` : ""}
                {compression.profile
                  ? `, ${t("partsA.contextReduction.profile", { profile: compression.profile })}`
                  : ""}
              </span>
            ) : compression.state === "unavailable" ? (
              <>
                <Badge tone={compression.failed ? "danger" : "warn"}>
                  {compression.failed
                    ? t("partsA.contextReduction.unavailableFailed")
                    : t("partsA.contextReduction.unavailableDirect")}
                </Badge>
                <span className="block font-mono text-xs text-ink-muted">
                  {compression.reason}
                </span>
              </>
            ) : (
              <span className="text-ink-muted">
                {t("partsA.contextReduction.endedBefore")}
              </span>
            )}
          </li>
        )}
      </ul>
      {savings && (
        <div
          className="mt-3 border-t border-line pt-3"
          data-testid="context-savings"
        >
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm">
              {t("partsA.contextReduction.removed", {
                removed: tokens(savings.tokensRemoved),
                before: tokens(savings.tokensBefore),
              })}
              {savings.tokensBefore > 0
                ? ` (${Math.round((savings.tokensRemoved / savings.tokensBefore) * 100)} %)`
                : ""}
            </p>
            <Provenance de="inferred" />
          </div>
          <p className="text-xs text-ink-muted">
            {t("partsA.contextReduction.savings", {
              compressed: savings.requestsCompressed,
              requests: savings.requests,
              retrievals: savings.retrievals,
            })}
          </p>
        </div>
      )}
    </Card>
  );
}

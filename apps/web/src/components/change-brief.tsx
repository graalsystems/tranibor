// SPDX-License-Identifier: Apache-2.0
"use client";

import { LevelBadge } from "@/components/level-badge";
import { LongText } from "@/components/ticket/request-card";
import { Badge } from "@/components/ui";
import {
  type ChangeBrief as Brief,
  verdictPasses,
  whoSaid,
} from "@/lib/change-brief";
import { useMessages } from "@/lib/i18n";
import { RISK_LEVELS, SIZE_LEVELS } from "@/lib/levels";

/**
 * What a person reads before approving a pull request or a reviewed specification (S101-06, ADR 0331 §5): what
 * the reviewers recommend and why, the risk and the size, each step's verdict, and what the reviews suggest. Above the decision, so the
 * person decides on it instead of opening each step.
 */
export function ChangeBrief({ brief }: { brief: Brief }) {
  const { t } = useMessages();
  return (
    <section
      className="mb-3 space-y-2 rounded border border-line p-3 text-sm"
      aria-label={t("project.item.brief.title")}
      data-testid="change-brief"
    >
      {brief.recommendation && (
        <div data-testid="brief-recommendation">
          <p className="font-medium">
            {t(
              brief.recommendation.decision === "approve"
                ? "project.item.brief.approve"
                : "project.item.brief.sendBack",
              { who: whoSaid(brief.recommendation) },
            )}
          </p>
          <p className="break-words text-ink-muted">
            {t("decision.recommendedWhy")} {brief.recommendation.reason}
          </p>
        </div>
      )}
      <dl className="flex flex-wrap items-center gap-x-4 gap-y-1">
        {brief.risk && (
          <div className="flex items-center gap-1">
            <dt className="text-ink-muted">{t("project.item.risk")}</dt>
            <dd>
              <LevelBadge
                value={brief.risk}
                levels={RISK_LEVELS}
                data-testid="brief-risk"
              />
            </dd>
          </div>
        )}
        {brief.size && (
          <div className="flex items-center gap-1">
            <dt className="text-ink-muted">{t("project.item.size")}</dt>
            <dd>
              <LevelBadge
                value={brief.size}
                levels={SIZE_LEVELS}
                data-testid="brief-size"
              />
            </dd>
          </div>
        )}
        {brief.verdicts.map((verdict) => (
          <div
            key={`${verdict.step ?? ""}-${verdict.output}`}
            className="flex items-center gap-1"
            data-testid="brief-verdict"
          >
            <dt className="text-ink-muted">{whoSaid(verdict)}</dt>
            <dd>
              <Badge
                tone={verdictPasses(verdict.value) ? "ok" : "warn"}
                data-verbatim
              >
                {verdict.value}
              </Badge>
            </dd>
          </div>
        ))}
      </dl>
      {brief.suggestions.map((entry) => (
        <div
          key={`${entry.step ?? ""}-${entry.output}`}
          data-testid="brief-suggestions"
        >
          <p className="mb-1 font-medium">
            {t("project.item.brief.suggestions", { who: whoSaid(entry) })}
          </p>
          <LongText text={entry.text} />
        </div>
      ))}
    </section>
  );
}

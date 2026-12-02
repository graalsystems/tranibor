// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge, Card, ReadState, Label } from "@/components/ui";
import { api } from "@/lib/api";
import { percent, shortDate, toSentenceCase } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { CrossBackendArm } from "@/lib/types";

/**
 * Does a review by another coding-agent backend than the implementer's catch more than a review by
 * the same one (S13-03)? The API counts, for each arm, the reviews that found something (a finding
 * filed, or an outcome other than `done`) and gives its verdict once each arm has five reviews. The
 * card says it next to DORA (S47-17), with the policy's `review.cross_backend` when it requires one.
 * The API words its verdict in lowercase; the card writes it in sentence case (ADR 0048).
 */
export function CrossBackendCard({ slug }: { slug: string }) {
  const report = useQuery({
    queryKey: ["cross-backend", slug],
    queryFn: () => api.crossBackend(slug),
  });
  const data = report.data;
  const { t } = useMessages();
  return (
    <Card
      eyebrow={t("partsA.crossBackend.eyebrow")}
      title={t("partsA.crossBackend.title")}
      action={
        data?.cross_backend_required ? (
          <Badge tone="accent">{t("partsA.crossBackend.required")}</Badge>
        ) : undefined
      }
    >
      {data === undefined ? (
        <ReadState lecture={report} quoi={t("partsA.crossBackend.what")} />
      ) : (
        <div className="space-y-4" data-testid="cross-backend">
          <div>
            <p className="text-sm font-semibold text-ink">
              {toSentenceCase(data.verdict)}
            </p>
            {data.detail && (
              <p className="mt-1 text-sm text-ink-muted">
                {toSentenceCase(data.detail)}
              </p>
            )}
            <p className="mt-1 text-xs text-ink-muted">
              {t("partsA.crossBackend.since", { date: shortDate(data.since) })}
            </p>
          </div>
          <div className="grid border-t border-line sm:grid-cols-2">
            <Arm
              label={t("partsA.crossBackend.other")}
              arm={data.other_backend}
            />
            <Arm
              label={t("partsA.crossBackend.same")}
              arm={data.same_backend}
            />
          </div>
        </div>
      )}
    </Card>
  );
}

function Arm({ label, arm }: { label: string; arm?: CrossBackendArm }) {
  const reviews = arm?.reviews ?? 0;
  const caught = arm?.caught ?? 0;
  const backends = arm?.backends ?? [];
  const { t } = useMessages();
  return (
    <div
      role="group"
      aria-label={label}
      className="border-line p-5 sm:[&:nth-child(2)]:border-l"
    >
      <Label>{label}</Label>
      <p className="mt-2 font-display text-2xl leading-none font-bold tracking-tight tabular-nums">
        {percent(arm?.catch_rate)}
      </p>
      <p className="mt-3 text-xs text-ink-muted">
        {t(
          reviews === 1
            ? "partsA.crossBackend.caught.one"
            : "partsA.crossBackend.caught.many",
          { caught, reviews },
        )}
      </p>
      <p className="mt-1 text-xs text-ink-muted">
        {backends.length ? (
          <>
            {t("partsA.crossBackend.backends")}{" "}
            <span className="font-mono">{backends.join(", ")}</span>
          </>
        ) : (
          t("partsA.crossBackend.noReview")
        )}
      </p>
    </div>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import {
  DEFAULT_TARGET_ACCURACY,
  DecisionCalibration,
  type ThresholdWording,
} from "@/components/workflows/decision-calibration";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";

/** The routing's calibration from the ledger (ADR 0123 §4): absent while it loads, its error when the API refuses. */
export function useRoutingCalibration(project: string) {
  return useQuery({
    queryKey: ["routing-calibration", project],
    queryFn: () => api.routingCalibration(project, DEFAULT_TARGET_ACCURACY),
    retry: false,
    staleTime: 60_000,
  });
}

/** The routing's wording: its threshold is the project's minimum confidence, not a workflow's `when`. */
export const ROUTING_WORDING: ThresholdWording = {
  lets: (_output, value, t) => t("workflow.routingCalibration.lets", { value }),
  none: (_output, t) => t("workflow.routingCalibration.none"),
  named: "workflow.routingCalibration.named",
  empty: "workflow.routingCalibration.empty",
};

/**
 * How well the decision model that routes the project's work items chose their workflow (ADR 0123
 * §4, S52-12): the step calibration's card over the routing's records — a routing is right when no
 * one changed the work item's workflow, or when the workflow a person moved it to is the model's
 * answer — with the project's minimum confidence where a step reads its workflow's threshold.
 */
export function RoutingCalibrationCard({ slug }: { slug: string }) {
  const { t } = useMessages();
  const read = useRoutingCalibration(slug);
  const minimum = read.data?.min_confidence;
  const thresholds =
    typeof minimum === "number"
      ? Object.fromEntries(
          (read.data?.questions ?? []).map((question) => [
            question.question,
            minimum,
          ]),
        )
      : undefined;
  return (
    <div className="space-y-2 text-sm">
      <p className="text-ink-muted">{t("workflow.routingCalibration.intro")}</p>
      <DecisionCalibration
        read={read}
        thresholds={thresholds}
        wording={ROUTING_WORDING}
      />
    </div>
  );
}

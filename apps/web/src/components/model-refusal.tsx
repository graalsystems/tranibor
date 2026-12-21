// SPDX-License-Identifier: Apache-2.0
"use client";

import { TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useMessages } from "@/lib/i18n";
import { useDataPolicyMode, type ModeKey } from "@/lib/data-policy";
import { modelHref } from "@/lib/library-models";

/**
 * A model the data policy forbids for the context a picker was asked for (ADR 0351, S106-20). The API says it
 * with `allowed: false` and a `refusal` sentence; with `allowed` absent, null or true a picker draws what it
 * always drew. The sentence is the API's, shown as it came: the console adds only its short label.
 */
export function isForbiddenModel(model: { allowed?: boolean | null } | undefined | null): boolean {
  return model?.allowed === false;
}

/**
 * What a picker does with a model, by the policy's mode (ADR 0351, S106-26), in one place: `off` shows nothing
 * whatever `allowed` says; `report` leaves a model the rules would refuse selectable, with a soft note; `enforce`
 * greys it. A picker reads this and never `allowed` alone.
 */
export type ModelVerdict = "ok" | "would-refuse" | "refuse";

export function verdictOf(mode: ModeKey, model: { allowed?: boolean | null } | undefined | null): ModelVerdict {
  if (!isForbiddenModel(model) || mode === "off") return "ok";
  return mode === "report" ? "would-refuse" : "refuse";
}

/** The verdict function of the organisation's current mode. */
export function useModelVerdict(org: string): (model: { allowed?: boolean | null } | undefined | null) => ModelVerdict {
  const mode = useDataPolicyMode(org);
  return (model) => verdictOf(mode, model);
}

/** "See what this model may be used for": the model's page in the library. */
export function ModelUseLink({ model, className }: { model: string; className?: string }) {
  const { t } = useMessages();
  return (
    <Link href={modelHref(model)} className={className ?? "underline"}>
      {t("agents.model.seeUse")}
    </Link>
  );
}

/**
 * The reason a model is greyed, as a line a field points to (`aria-describedby`). With `current`, the model is
 * the field's value, which the policy no longer admits: the line is a warning (an icon and words, never colour
 * alone) that says the agent's runs will be refused once the policy is enforced. Saving is not blocked here:
 * the API judges.
 */
export function ModelRefusal({
  id,
  model,
  refusal,
  current = false,
  soft = false,
}: {
  id: string;
  model: string;
  refusal?: string | null;
  current?: boolean;
  /** `report` mode: nothing is refused, the line only says what would be (no warning, no alarm). */
  soft?: boolean;
}) {
  const { t } = useMessages();
  const warn = current && !soft;
  return (
    <p
      id={id}
      data-testid={soft ? "model-would-refuse" : current ? "model-refusal-current" : "model-refusal"}
      className={warn ? "flex items-start gap-1.5 text-xs text-warn" : "text-xs text-ink-muted"}
    >
      {warn && <TriangleAlert aria-hidden className="mt-0.5 size-3.5 shrink-0" />}
      <span>
        {warn && <>{t("agents.model.forbiddenNow")} </>}
        {soft && <>{t("agents.model.wouldBeRefused")} </>}
        {refusal} <ModelUseLink model={model} />
      </span>
    </p>
  );
}

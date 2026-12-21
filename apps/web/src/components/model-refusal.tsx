// SPDX-License-Identifier: Apache-2.0
"use client";

import { TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useMessages } from "@/lib/i18n";
import { modelHref } from "@/lib/library-models";

/**
 * A model the data policy forbids for the context a picker was asked for (ADR 0351, S106-20). The API says it
 * with `allowed: false` and a `refusal` sentence; with `allowed` absent, null or true a picker draws what it
 * always drew. The sentence is the API's, shown as it came: the console adds only its short label.
 */
export function isForbiddenModel(model: { allowed?: boolean | null } | undefined | null): boolean {
  return model?.allowed === false;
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
}: {
  id: string;
  model: string;
  refusal?: string | null;
  current?: boolean;
}) {
  const { t } = useMessages();
  return (
    <p
      id={id}
      data-testid={current ? "model-refusal-current" : "model-refusal"}
      className={current ? "flex items-start gap-1.5 text-xs text-warn" : "text-xs text-ink-muted"}
    >
      {current && <TriangleAlert aria-hidden className="mt-0.5 size-3.5 shrink-0" />}
      <span>
        {current && <>{t("agents.model.forbiddenNow")} </>}
        {refusal} <ModelUseLink model={model} />
      </span>
    </p>
  );
}

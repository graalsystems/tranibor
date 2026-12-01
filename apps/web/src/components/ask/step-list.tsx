// SPDX-License-Identifier: Apache-2.0
"use client";

import { Check, Loader2, X } from "lucide-react";
import type { AgentStep } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

/** What the assistant did to answer, one line each, in the words the server gave (S63-52). */
export function StepList({ steps }: { steps: readonly AgentStep[] }) {
  const { t } = useMessages();
  if (steps.length === 0) return null;
  return (
    <ul className="space-y-0.5 text-xs text-ink-muted" aria-label={t("ask.steps")}>
      {steps.map((step) => (
        <li key={step.id} className="flex items-center gap-1.5">
          {step.state === "done" ? (
            <Check size={12} aria-label={t("ask.stepDone")} />
          ) : step.state === "failed" ? (
            <X size={12} aria-label={t("ask.stepFailed")} />
          ) : (
            <Loader2 size={12} className="motion-safe:animate-spin" aria-label={t("ask.stepRunning")} />
          )}
          <span>{step.label}</span>
        </li>
      ))}
    </ul>
  );
}

/** The steps of a turn as they arrive: a step is told started, then done or failed, under the same id. */
export function withStep(steps: readonly AgentStep[], step: AgentStep): AgentStep[] {
  const at = steps.findIndex((s) => s.id === step.id);
  if (at < 0) return [...steps, step];
  return steps.map((s, index) => (index === at ? { ...s, ...step } : s));
}

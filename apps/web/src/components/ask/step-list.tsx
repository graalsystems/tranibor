// SPDX-License-Identifier: Apache-2.0
"use client";

import { Check, Loader2, X } from "lucide-react";
import { useEffect, useState } from "react";
import type { AgentStep } from "@/lib/assistants-api";
import { askErrorKey } from "@/lib/ask-errors";
import { useSourceTitle } from "@/components/source-name";
import { CATALOGUES, useMessages, type MessageKey } from "@/lib/i18n";

/**
 * What the assistant did to answer, one line each, in the words the server gave (S63-52). While the turn runs
 * the list is open; once the answer is there (`settled`) it folds into one line, "Read 3 things", that opens
 * on the list.
 */
export function StepList({ steps, settled = false }: { steps: readonly AgentStep[]; settled?: boolean }) {
  const { t } = useMessages();
  if (steps.length === 0) return null;
  const list = <Lines steps={steps} />;
  if (!settled) return list;
  return (
    <details className="text-xs text-ink-muted" data-testid="steps-summary">
      <summary className="cursor-pointer">
        {/* A turn that wrote or edited an artifact did more than read. */}
        {steps.some((s) => s.label_key === "ask.step.write_artifact.done" || s.label_key === "ask.step.edit_artifact.done") ? t("ask.steps") : steps.length === 1 ? t("ask.stepsReadOne") : t("ask.stepsRead", { n: steps.length })}
      </summary>
      {list}
    </details>
  );
}

/**
 * How long a long answer has been on its way (ADR 0361 §7): from 10 s the time, and from 20 s that the page may
 * be left (a turn is sent `detach`ed). It ticks alone, so the thread is not drawn again each second. The number is
 * silent to a screen reader; the sentence is added once, in the thread's polite region.
 */
export function LongAnswer({ since }: { since: number }) {
  const { t } = useMessages();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const n = Math.floor((now - since) / 1000);
  if (n < 10) return null;
  return (
    <p className="text-xs text-ink-muted" data-testid="long-answer">
      <span aria-hidden className="tabular-nums">
        {n >= 60 && `${t("ask.research.elapsedMin", { n: Math.floor(n / 60) })} `}
        {t("ask.research.elapsedS", { n: n % 60 })}
      </span>
      {n >= 20 && <span className="block">{t("ask.mayLeave")}</span>}
    </p>
  );
}

function Lines({ steps }: { steps: readonly AgentStep[] }) {
  const { t } = useMessages();
  const titleOf = useSourceTitle();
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
          <span>{step.connector ? t("ask.stepNotConnected", { name: titleOf(step.connector) }) : stepLabel(step, t)}</span>
          {step.state === "failed" && !step.connector && <span>{t(askErrorKey("tool_failed"))}</span>}
        </li>
      ))}
    </ul>
  );
}

type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

const isKey = (key: string): key is MessageKey => key in CATALOGUES.en;

/**
 * A step in the person's language (S63-97): the server's `label_key` and `params`, said by the catalogue. A
 * `what_key` param is itself a key (the generic words of a call: "the documents"), said first and filling
 * `what`; a `query` follows the label, as the server's English `label` has it. An `engine` is the search engine
 * that answered a web search: the step names it, since it is who read the question. A step without a key, or
 * with one this console does not know (an older console, a newer server; a journal row written before the
 * keys), is shown as its `label`, in English.
 */
export function stepLabel(step: AgentStep, t: Translate): string {
  const key = step.label_key;
  if (!key || !isKey(key)) return step.label;
  const { what_key: whatKey, query, ...values } = step.params ?? {};
  if (whatKey && isKey(whatKey)) values.what = t(whatKey, values);
  const text = values.engine ? t("ask.stepSearchedWith", { engine: values.engine }) : t(key, values);
  return query ? `${text}: ${query}` : text;
}

/** The steps of a turn as they arrive: a step is told started, then done or failed, under the same id. */
export function withStep(steps: readonly AgentStep[], step: AgentStep): AgentStep[] {
  const at = steps.findIndex((s) => s.id === step.id);
  if (at < 0) return [...steps, step];
  return steps.map((s, index) => (index === at ? { ...s, ...step } : s));
}

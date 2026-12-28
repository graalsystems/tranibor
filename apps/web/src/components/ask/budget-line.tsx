// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ConversationBudget } from "@tranibor/contracts/api";
import { useState } from "react";
import { Button } from "@/components/ui";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import type { MessageKey } from "@/lib/i18n/en";

/**
 * What a discussion has left to spend (S102-28), near its box: "2.54 $ of 5 $ spent in this discussion · 12 $ of
 * 50 $ this month". The figures are the API's, read by the code that refuses a turn (`budget` of the conversation),
 * so the line reaches its cap when the turn is refused. From 80 % of a cap it turns to a warning that says what to
 * do, one per cap that is near (the month's is not hidden by the discussion's, which extending does not move); a
 * refused turn names its cap (`budgetRefusalKey`). Found in production: a person had spent 3.85 $ of a 5 $
 * discussion without it ever saying so. Near the discussion's own cap, a button adds to it (S102-29): the discussion
 * goes on with its history, and the person's month still binds. When the installation's month is nearly spent and it
 * answers with a cheaper model (ADR 0389), the line says which, and instead of which.
 */

/** From this share of a cap on, the line warns. */
export const NEAR_SHARE = 0.8;

/** The caps a refused turn names (`cap` of a 409 `budget_exhausted`), each with what to do. */
const REFUSED: Record<string, MessageKey> = {
  conversation: "ask.budget.refused.conversation",
  person_month: "ask.budget.refused.person_month",
  installation_month: "ask.budget.refused.installation_month",
};

function near(spent: number | null | undefined, cap: number | null | undefined): boolean {
  return cap != null && spent != null && (cap <= 0 || spent / cap >= NEAR_SHARE);
}

/** The warnings the budget calls for, the discussion's first (extending it is the person's own remedy). */
export function budgetWarnings(budget: ConversationBudget | null | undefined): MessageKey[] {
  if (!budget) return [];
  const found: MessageKey[] = [];
  if (near(budget.conversation_spent_usd, budget.conversation_cap_usd)) found.push("ask.budget.nearConversation");
  if (near(budget.month_spent_usd, budget.month_cap_usd)) found.push("ask.budget.nearMonth");
  return found;
}

/**
 * The message of a turn refused for its budget: the cap the server named, else (a turn whose key ran out on its
 * way, `budget_exceeded`) the one of the discussion's caps with the least left, if it is spent; null when none
 * can be named, and the generic message stands.
 */
export function budgetRefusalKey(cap: string | null | undefined, budget: ConversationBudget | null | undefined): MessageKey | null {
  if (cap) return REFUSED[cap] ?? null;
  if (!budget) return null;
  const left = budget.conversation_cap_usd - budget.conversation_spent_usd;
  const monthLeft = budget.month_cap_usd != null && budget.month_spent_usd != null ? budget.month_cap_usd - budget.month_spent_usd : null;
  if (monthLeft != null && monthLeft < left) return monthLeft < 0.01 ? REFUSED.person_month! : null;
  return left < 0.01 ? REFUSED.conversation! : null;
}

export function BudgetLine({
  budget,
  onExtend,
  labelOf = (model) => model,
}: {
  budget: ConversationBudget | null | undefined;
  /** What a model's name reads as; the name itself without it. */
  labelOf?: (model: string) => string;
  /** Adds to the discussion's cap, given the cap shown; without it no button is offered. */
  onExtend?: (seenCap: number) => Promise<unknown>;
}) {
  const { t, locale } = useMessages();
  const [extending, setExtending] = useState(false);
  const [failed, setFailed] = useState(false);
  if (!budget) return null;
  const money = new Intl.NumberFormat(locale, { style: "currency", currency: "USD", minimumFractionDigits: 0, maximumFractionDigits: 2 });
  const monthly = budget.month_cap_usd != null && budget.month_spent_usd != null;
  const line = monthly
    ? t("ask.budget.lineMonth", {
        spent: money.format(budget.conversation_spent_usd),
        cap: money.format(budget.conversation_cap_usd),
        monthSpent: money.format(budget.month_spent_usd!),
        monthCap: money.format(budget.month_cap_usd!),
      })
    : t("ask.budget.line", { spent: money.format(budget.conversation_spent_usd), cap: money.format(budget.conversation_cap_usd) });
  const warnings = budgetWarnings(budget);
  const step = warnings.includes("ask.budget.nearConversation") ? budget.extension_usd : null;
  async function extend() {
    setExtending(true);
    setFailed(false);
    try {
      await onExtend!(budget!.conversation_cap_usd);
    } catch {
      setFailed(true);
    } finally {
      setExtending(false);
    }
  }
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 px-3">
      <p
        data-testid="budget-line"
        role={warnings.length > 0 ? "status" : undefined}
        className={cn("text-xs", warnings.length > 0 ? "text-warn" : "text-ink-muted")}
      >
        <span>{line}</span>
        {budget.reduced_model && budget.reduced_from && (
          <span role="status" className="block font-medium text-warn">
            {t("ask.budget.reduced", { model: labelOf(budget.reduced_model), instead: labelOf(budget.reduced_from) })}
          </span>
        )}
        {warnings.map((warning) => (
          <span key={warning} className="block font-medium">
            {t(warning)}
          </span>
        ))}
      </p>
      {onExtend && step != null && (
        <Button size="sm" disabled={extending} onClick={() => void extend()}>
          {t("ask.budget.extend", { amount: money.format(step) })}
        </Button>
      )}
      {failed && (
        <p role="alert" className="w-full text-xs text-danger-text">
          {t("ask.budget.extendFailed")}
        </p>
      )}
    </div>
  );
}

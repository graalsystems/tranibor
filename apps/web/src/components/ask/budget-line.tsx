// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ConversationBudget } from "@tranibor/contracts/api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import type { MessageKey } from "@/lib/i18n/en";

/**
 * What a discussion has left to spend (S102-28), near its box: "2.54 $ of 5 $ spent in this discussion · 12 $ of
 * 50 $ this month". The figures are the API's, read by the code that refuses a turn (`budget` of the conversation),
 * so the line reaches its cap when the turn is refused. From 80 % of a cap it turns to a warning that says what to
 * do; a refused turn names its cap (`budgetRefusalKey`). Found in production: a person had spent 3.85 $ of a 5 $
 * discussion without it ever saying so.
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

/** The warning the budget calls for, the discussion's first (a new discussion is the person's own remedy). */
export function budgetWarning(budget: ConversationBudget | null | undefined): MessageKey | null {
  if (!budget) return null;
  if (near(budget.conversation_spent_usd, budget.conversation_cap_usd)) return "ask.budget.nearConversation";
  if (near(budget.month_spent_usd, budget.month_cap_usd)) return "ask.budget.nearMonth";
  return null;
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

export function BudgetLine({ budget }: { budget: ConversationBudget | null | undefined }) {
  const { t, locale } = useMessages();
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
  const warning = budgetWarning(budget);
  return (
    <p
      data-testid="budget-line"
      role={warning ? "status" : undefined}
      className={cn("px-3 text-xs", warning ? "text-warn" : "text-ink-muted")}
    >
      <span>{line}</span>
      {warning && <span className="block font-medium">{t(warning)}</span>}
    </p>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { Info } from "lucide-react";
import { Popover } from "@/components/popover";
import type { ConversationMessage } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { ICON_ACTION } from "./message-actions";

type Usage = NonNullable<ConversationMessage["usage"]>;

/**
 * What an answer cost (S63-87), behind a small icon button in the answer's row of actions (S63-91): the model that answered, the tokens in
 * and out, the tools it called, the money and the time of its turn. Nothing when the turn left no record.
 */
export function AnswerDetails({ usage, onRunner = false }: { usage: Usage | null | undefined; onRunner?: boolean }) {
  const { t, locale } = useMessages();
  if (!usage) return null;
  const number = new Intl.NumberFormat(locale);
  const money = new Intl.NumberFormat(locale, { style: "currency", currency: "USD", maximumFractionDigits: 4 });
  const seconds = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  const rows: [string, string][] = [
    [t("ask.detailsModel"), usage.provider_model ?? usage.model ?? t("ask.detailsUnknown")],
    [t("ask.detailsTokensIn"), number.format(usage.input_tokens ?? 0)],
    [t("ask.detailsTokensOut"), number.format(usage.output_tokens ?? 0)],
    [t("ask.detailsTools"), number.format(usage.tool_calls ?? 0)],
    // An answer on the person's runner is paid by their plan, not by the organisation: no dollar figure (S89-41).
    ...(onRunner ? [] : [[t("ask.detailsCost"), usage.cost_usd == null ? t("ask.detailsUnknown") : money.format(usage.cost_usd)] as [string, string]]),
    [t("ask.detailsDuration"), usage.duration_s == null ? t("ask.detailsUnknown") : t("ask.detailsSeconds", { n: seconds.format(usage.duration_s) })],
  ];
  return (
    <Popover
      label={t("ask.details")}
      trigger={
        <button type="button" aria-label={t("ask.details")} title={t("ask.details")} className={ICON_ACTION}>
          <Info size={15} aria-hidden />
        </button>
      }
    >
      <dl className="grid max-w-[min(22rem,calc(100vw-2rem))] grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs" data-testid="answer-details">
        {rows.map(([name, value]) => (
          <div key={name} className="contents">
            <dt className="text-ink-muted">{name}</dt>
            <dd className="break-all font-mono">{value}</dd>
          </div>
        ))}
      </dl>
    </Popover>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { Info } from "lucide-react";
import { Popover } from "@/components/popover";
import type { ConversationMessage } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { contextView } from "@/lib/context-breakdown";
import { useMessages } from "@/lib/i18n";
import { prettyModelName } from "@/lib/model-name";
import type { ContextBreakdown } from "@/lib/types";
import { HUE_CLASSES } from "@/lib/workflow-hue";
import { ICON_ACTION } from "./message-actions";

type Usage = NonNullable<ConversationMessage["usage"]>;

/** One line of the details: a name, a value, and whether it is a part of the line above. */
interface Row {
  name: string;
  value: string;
  part?: boolean;
  title?: string;
}

/**
 * What an answer cost (S63-87), behind a small icon button in the answer's row of actions (S63-91): the model that answered, the tokens in
 * (with what the provider's cache served, S63-140) and out, the calls, the money and the time of its turn, then what filled the model's
 * context at its last call, section by section. Nothing when the turn left no record.
 */
export function AnswerDetails({ usage, onRunner = false }: { usage: Usage | null | undefined; onRunner?: boolean }) {
  const { t, locale } = useMessages();
  if (!usage) return null;
  const number = new Intl.NumberFormat(locale);
  const money = new Intl.NumberFormat(locale, { style: "currency", currency: "USD", maximumFractionDigits: 4 });
  const seconds = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  const unknown = t("ask.detailsUnknown");
  const model = usage.provider_model ?? usage.model;
  const input = usage.input_tokens ?? 0;
  const read = usage.cache_read_tokens ?? null;
  const written = usage.cache_write_tokens ?? null;
  const rows: Row[] = [
    { name: t("ask.detailsModel"), value: prettyModelName(model)?.name ?? unknown, title: model ?? undefined },
    // Each model call sends the whole context again: the number of calls is what explains the total.
    ...(usage.model_calls != null ? [{ name: t("ask.detailsCalls"), value: number.format(usage.model_calls) }] : []),
    { name: t("ask.detailsTokensIn"), value: number.format(input) },
    ...(read !== null && written !== null && read + written > 0
      ? [
          { name: t("ask.detailsCacheRead"), value: number.format(read), part: true },
          { name: t("ask.detailsCacheWrite"), value: number.format(written), part: true },
          { name: t("ask.detailsUncached"), value: number.format(Math.max(0, input - read - written)), part: true },
        ]
      : []),
    { name: t("ask.detailsTokensOut"), value: number.format(usage.output_tokens ?? 0) },
    { name: t("ask.detailsTools"), value: number.format(usage.tool_calls ?? 0) },
    // An answer on the person's runner is paid by their plan, not by the organisation: no dollar figure (S89-41).
    // Nor on the AI account they lent, which the details name in its place (ADR 0307).
    ...(usage.credential === "subscription" ? [{ name: t("ask.detailsPaidBy"), value: t("ask.detailsMyAccount") }] : []),
    ...(onRunner || usage.credential === "subscription" ? [] : [{ name: t("ask.detailsCost"), value: usage.cost_usd == null ? unknown : money.format(usage.cost_usd) }]),
    {
      name: t("ask.detailsDuration"),
      value: usage.duration_s == null ? unknown : t("ask.detailsSeconds", { n: seconds.format(usage.duration_s) }),
    },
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
      <div className="max-w-[min(24rem,calc(100vw-2rem))] space-y-3 text-xs" data-testid="answer-details">
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          {rows.map((row) => (
            <div key={row.name} className="contents">
              <dt className={cn("text-ink-muted", row.part && "pl-3")}>{row.name}</dt>
              <dd className="text-right font-mono break-all tabular-nums" title={row.title}>
                {row.value}
              </dd>
            </div>
          ))}
        </dl>
        {usage.without_result && usage.credential !== "subscription" && !onRunner && usage.cost_usd != null && (
          <p className="text-ink-muted" data-testid="answer-without-result">
            {t("ask.detailsWithoutResult", { cost: money.format(usage.cost_usd) })}
          </p>
        )}
        {usage.context && <AnswerContext context={usage.context} locale={locale} />}
      </div>
    </Popover>
  );
}

/** What filled the model's context at the answer's last call (ADR 0141): the total is the model's count, the split an estimate. */
function AnswerContext({ context, locale }: { context: ContextBreakdown; locale: string }) {
  const { t } = useMessages();
  const number = new Intl.NumberFormat(locale);
  const share = new Intl.NumberFormat(locale, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const view = contextView(context);
  const total =
    view.window === null
      ? number.format(view.total)
      : `${number.format(view.total)} / ${number.format(view.window)} (${share.format(view.total / view.window)})`;
  return (
    <section className="space-y-1.5 border-t border-line pt-2" data-testid="answer-context">
      <p className="flex items-baseline justify-between gap-3">
        <span className="font-medium">{t("ask.detailsContext")}</span>
        <span className="font-mono tabular-nums">{total}</span>
      </p>
      <div className="flex h-1.5 w-full overflow-hidden rounded-sm bg-surface-sunken" aria-hidden>
        {view.rows.map((row) => (
          <div key={row.key} className={HUE_CLASSES[row.hue].solid} style={{ width: `${row.share * 100}%` }} />
        ))}
      </div>
      <dl className="grid grid-cols-[1fr_auto_auto] gap-x-3 gap-y-1">
        {view.rows.map((row) => (
          <div key={row.key} className="contents">
            <dt className="flex items-center gap-2 text-ink-muted">
              <span aria-hidden className={cn("inline-block size-2 shrink-0 rounded-xs", HUE_CLASSES[row.hue].solid)} />
              {row.label}
            </dt>
            <dd className="text-right font-mono tabular-nums">{number.format(row.tokens)}</dd>
            <dd className="text-right font-mono tabular-nums">{share.format(row.share)}</dd>
          </div>
        ))}
        {view.free !== null && view.freeShare !== null && (
          <div className="contents">
            <dt className="flex items-center gap-2 text-ink-muted">
              <span aria-hidden className="inline-block size-2 shrink-0 rounded-xs border border-line bg-surface-sunken" />
              {t("partsA.contextBreakdown.freeSpace")}
            </dt>
            <dd className="text-right font-mono tabular-nums">{number.format(view.free)}</dd>
            <dd className="text-right font-mono tabular-nums">{share.format(view.freeShare)}</dd>
          </div>
        )}
      </dl>
      <p className="text-ink-muted">{t("ask.detailsContextNote")}</p>
    </section>
  );
}

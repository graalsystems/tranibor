// SPDX-License-Identifier: Apache-2.0
"use client";

import { InfoTip } from "@/components/info-tip";
import { Alert } from "@/components/ui";
import { percent, shortDate, tokens } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { LentSubscriptionUsage } from "@/lib/types";

type Window = LentSubscriptionUsage["windows"][number];

const WINDOWS: Record<Window["window"], MessageKey> = {
  five_hour: "shell.aiAccounts.usage.window.five_hour",
  seven_day: "shell.aiAccounts.usage.window.seven_day",
  seven_day_opus: "shell.aiAccounts.usage.window.seven_day_opus",
  seven_day_sonnet: "shell.aiAccounts.usage.window.seven_day_sonnet",
};

/** One of the plan's windows: how full, until when, and a line where my runs stop. */
function WindowBar({ window, limit }: { window: Window; limit: number }) {
  const { t } = useMessages();
  const name = t(WINDOWS[window.window]);
  const used = t("shell.aiAccounts.usage.used", {
    used: percent(window.used_percent / 100),
    when: shortDate(window.resets_at),
  });
  const share = Math.min(Math.max(window.used_percent, 0), 100);
  return (
    <li className="space-y-1">
      <div className="flex flex-wrap justify-between gap-x-3 text-xs">
        <span className="text-ink">{name}</span>
        <span className="text-ink-muted">{used}</span>
      </div>
      <div
        role="meter"
        aria-label={name}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={share}
        aria-valuetext={used}
        className="relative h-1.5 w-full overflow-hidden rounded-pill bg-surface-muted"
      >
        <div
          className={share >= limit ? "h-full bg-warn" : "h-full bg-primary"}
          style={{ width: `${share}%` }}
        />
        {limit < 100 && (
          <div aria-hidden className="absolute inset-y-0 w-0.5 bg-ink" style={{ left: `${limit}%` }} />
        )}
      </div>
    </li>
  );
}

/**
 * What is known of the use of an AI account of mine (ADR 0304): how full its plan's windows were when the
 * vendor last said so, whoever filled them; until when what I keep for myself holds my runs off it; and the
 * tokens my runs and my answers in Ask used here. When the vendor said it, and that it does not tell the plan's type to this kind
 * of token, sit in the (i) next to the title (S91-34).
 */
export function AiAccountUsage({
  subscription,
  usage,
  reserve,
}: {
  subscription: string;
  usage: LentSubscriptionUsage;
  /** What I keep for myself, as it is saved, in percent. */
  reserve: number;
}) {
  const { t } = useMessages();
  return (
    <section className="max-w-md space-y-2" aria-label={t("shell.aiAccounts.usage.title")}>
      <p className="flex items-center gap-1 text-xs font-medium text-ink">
        {t("shell.aiAccounts.usage.title")}
        <InfoTip label={t("shell.infoTip.about", { title: t("shell.aiAccounts.usage.title") })}>
          {usage.measured_at && (
            <span className="block">
              {t("shell.aiAccounts.usage.measured", { subscription, when: shortDate(usage.measured_at) })}
            </span>
          )}
          <span className={usage.measured_at ? "mt-1.5 block" : "block"}>
            {t("shell.aiAccounts.usage.plan", { subscription })}
          </span>
        </InfoTip>
      </p>
      {usage.windows.length > 0 && (
        <ul className="space-y-2">
          {usage.windows.map((window) => (
            <WindowBar key={window.window} window={window} limit={100 - reserve} />
          ))}
        </ul>
      )}
      {!usage.measured_at && (
        <p className="text-xs text-ink-muted">{t("shell.aiAccounts.usage.unknown", { subscription })}</p>
      )}
      {usage.reserved_until && (
        <Alert tone="warn">
          {t("shell.aiAccounts.usage.reserved", { when: shortDate(usage.reserved_until) })}
        </Alert>
      )}
      <p className="text-xs text-ink-muted">
        {t("shell.aiAccounts.usage.spent", {
          days: usage.days,
          runs: usage.runs,
          answers: usage.answers,
          in: tokens(usage.tokens_in),
          cached: tokens(usage.tokens_cached),
          out: tokens(usage.tokens_out),
        })}
      </p>
    </section>
  );
}

// SPDX-License-Identifier: Apache-2.0
import { cn } from "@/lib/cn";
import { EFFORT_LABEL_KEYS, EFFORTS } from "@/lib/effort";
import { useMessages } from "@/lib/i18n";
import type { Effort } from "@/lib/types";

/**
 * The effort of ADR 0255 as a gauge (S91-21): four bars, filled from the left up to the level, so low,
 * medium, high and max read at a glance. `auto` leaves every bar empty (the provider decides), and the word
 * stays beside it: the bars are a picture of the word, never the only carrier of it.
 */
export function EffortGauge({
  effort,
  label,
  testId,
  className,
}: {
  effort: Effort;
  /** What the gauge measures, in the visible words: "effort", or "configured effort". */
  label?: string;
  testId?: string;
  className?: string;
}) {
  const { t } = useMessages();
  const filled = EFFORTS.indexOf(effort);
  const bars = EFFORTS.slice(1);
  return (
    <span
      data-testid={testId}
      data-effort={effort}
      className={cn("inline-flex items-center gap-1.5 whitespace-nowrap text-ink-muted", className)}
    >
      <span aria-hidden className="inline-flex items-end gap-px" data-testid={testId ? `${testId}-bars` : undefined}>
        {bars.map((level, i) => (
          <span
            key={level}
            data-on={i < filled}
            className={cn("w-[3px] rounded-[1px]", i < filled ? "bg-agent-line" : "bg-line-strong")}
            style={{ height: 4 + 2 * i }}
          />
        ))}
      </span>
      <span>
        {t(EFFORT_LABEL_KEYS[effort])}
        {label ? ` ${label}` : ""}
      </span>
    </span>
  );
}

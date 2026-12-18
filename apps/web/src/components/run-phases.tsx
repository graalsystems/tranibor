// SPDX-License-Identifier: Apache-2.0
"use client";

import { duration } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { RunPhases as Phases } from "@/lib/types";
import { cn } from "@/lib/cn";

/** Below this, a run did not wait for a slot: the executor admitted it as it was queued. */
const NO_WAIT_S = 1;

/**
 * A run's phases (ADR 0326) in one line: the wait for a runner slot apart from the work, the start of
 * its sandbox and the settling of its outcome. A run's duration mixed the four: one that "took" 15 min
 * for five model calls had waited for one of three slots. Each part is said only when measured; nothing
 * when no part is (a run before the phases were measured).
 */
export function RunPhases({
  phases,
  className,
}: {
  phases?: Phases | null;
  className?: string;
}) {
  const { t } = useMessages();
  if (!phases) return null;
  const time = (seconds: number) =>
    seconds >= 1 ? duration(seconds) : t("project.run.phases.underASecond");
  const parts: Array<{ key: string; text: string }> = [];
  const { waited_s, start_s, work_s, settle_s } = phases;
  if (waited_s != null) {
    parts.push({
      key: "waited",
      text:
        waited_s >= NO_WAIT_S
          ? t("project.run.phases.waited", { time: time(waited_s) })
          : t("project.run.phases.noWait"),
    });
  }
  if (start_s != null && start_s >= NO_WAIT_S) {
    parts.push({
      key: "start",
      text: t("project.run.phases.start", { time: time(start_s) }),
    });
  }
  if (work_s != null) {
    parts.push({
      key: "work",
      text: t("project.run.phases.work", { time: time(work_s) }),
    });
  }
  if (settle_s != null) {
    parts.push({
      key: "settle",
      text: t("project.run.phases.settle", { time: time(settle_s) }),
    });
  }
  if (parts.length === 0) return null;
  return (
    <p
      className={cn("text-xs text-ink-muted", className)}
      data-testid="run-phases"
      title={t("project.run.phases.title")}
    >
      {parts.map((part, index) => (
        <span key={part.key} data-testid={`run-phase-${part.key}`}>
          {index > 0 ? " · " : ""}
          {part.text}
        </span>
      ))}
    </p>
  );
}

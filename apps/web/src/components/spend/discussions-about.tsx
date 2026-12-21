// SPDX-License-Identifier: Apache-2.0
"use client";

import { usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { CostReport } from "@/lib/types";

/**
 * What the discussions about a project cost (ADR 0348 §11): paid by each person's space and not in the project's
 * total, said as one amount and a count, never a title or a word. Nothing when the report carries none (the
 * organisation's) or nobody discussed the project.
 */
export function DiscussionsAboutSpend({ report }: { report: CostReport | undefined }) {
  const { t } = useMessages();
  const about = report?.discussions_about;
  if (!about || about.count === 0) return null;
  return (
    <p className="text-sm text-ink-muted" data-testid="discussions-about-spend">
      {t(about.count === 1 ? "shell.costs.discussionsAboutOne" : "shell.costs.discussionsAboutMany", {
        amount: usd(about.spent_usd),
        count: about.count,
      })}
    </p>
  );
}

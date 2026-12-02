// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Card, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { percent, usd } from "@/lib/format";
import type { MemoryAbGroup } from "@/lib/types";
import { acceptanceRate } from "@/lib/neutral-names";

const WEEKS = [4, 12, 26] as const;

/**
 * Do tickets go better with a memory? The organisation's tickets over the last weeks, split into the
 * projects whose runs read a memory and the ones whose runs do not, with the report's own verdict.
 */
export function MemoryAbReportCard({ org }: { org: string }) {
  const { t } = useMessages();
  const [weeks, setWeeks] = useState<number>(4);
  const report = useQuery({
    queryKey: ["memory-ab-report", org, weeks],
    queryFn: () => api.memoryAbReport(org, weeks),
  });
  return (
    <Card
      title={t("partsB.memoryAb.title")}
      action={
        <label className="flex items-center gap-2 text-xs text-ink-muted">
          {t("partsB.memoryAb.period")}
          <Select
            value={String(weeks)}
            onChange={(e) => setWeeks(Number(e.target.value))}
          >
            {WEEKS.map((w) => (
              <option key={w} value={String(w)}>
                {t("partsB.memoryAb.weeks", { n: w })}
              </option>
            ))}
          </Select>
        </label>
      }
    >
      {report.isError ? (
        <ErrorNote>
          {report.error instanceof Error
            ? report.error.message
            : t("partsB.memoryAb.refused")}
        </ErrorNote>
      ) : !report.data ? (
        <p className="text-sm text-ink-muted">{t("partsB.memoryAb.reading")}</p>
      ) : (
        <div className="space-y-3">
          <p className="text-sm font-medium text-ink" data-testid="ab-verdict">
            {report.data.verdict}
          </p>
          {report.data.detail && (
            <p className="text-sm text-ink-muted">{report.data.detail}</p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <Group
              title={t("partsB.memoryAb.with")}
              group={report.data.with_memory}
            />
            <Group
              title={t("partsB.memoryAb.without")}
              group={report.data.without_memory}
            />
          </div>
        </div>
      )}
    </Card>
  );
}

function Group({ title, group }: { title: string; group?: MemoryAbGroup }) {
  const { t } = useMessages();
  return (
    <section
      aria-label={title}
      className="space-y-1 rounded-md border border-line p-3 text-sm"
    >
      <h3 className="text-xs font-semibold text-ink">{title}</h3>
      {group ? (
        <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 text-xs">
          <dt className="text-ink-muted">{t("partsB.memoryAb.tickets")}</dt>
          <dd>{group.tickets ?? 0}</dd>
          <dt className="text-ink-muted">{t("partsB.memoryAb.firstPass")}</dt>
          <dd>
            {acceptanceRate(group) === undefined
              ? "—"
              : percent(acceptanceRate(group))}
          </dd>
          <dt className="text-ink-muted">
            {t("partsB.memoryAb.costPerTicket")}
          </dt>
          <dd>{usd(group.cost_per_ticket_usd)}</dd>
          <dt className="text-ink-muted">{t("partsB.memoryAb.projects")}</dt>
          <dd>{group.projects?.length ? group.projects.join(", ") : "—"}</dd>
        </dl>
      ) : (
        <p className="text-xs text-ink-muted">{t("partsB.memoryAb.noData")}</p>
      )}
    </section>
  );
}

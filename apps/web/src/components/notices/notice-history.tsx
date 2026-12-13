// SPDX-License-Identifier: Apache-2.0
"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import { useState } from "react";
import { useEventLabel } from "@/components/notices/notice-routing";
import { Badge, Card, Empty, ReadState, TBody, TD, TH, THead, TR, Table, type Tone } from "@/components/ui";
import { relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { NoticeOptions, NoticeRecordList } from "@/lib/types";

type Status = NoticeRecordList["items"][number]["status"];

const STATUS: Record<Status, { tone: Tone; word: MessageKey }> = {
  queued: { tone: "waiting", word: "project.notices.status.queued" },
  sent: { tone: "ok", word: "project.notices.status.sent" },
  moot: { tone: "neutral", word: "project.notices.status.moot" },
  undelivered: { tone: "danger", word: "project.notices.status.undelivered" },
  unrouted: { tone: "warn", word: "project.notices.status.unrouted" },
};
const LOST: Status[] = ["undelivered", "unrouted"];

/** The last notices and what became of each: one that told nobody is shown, never silent (ADR 0294 §8). */
export function NoticeHistory({
  notices,
  events,
}: {
  notices: UseQueryResult<NoticeRecordList>;
  events: NoticeOptions["events"];
}) {
  const { t } = useMessages();
  const labelOf = useEventLabel(events);
  const [lostOnly, setLostOnly] = useState(false);
  const all = notices.data?.items ?? [];
  const lost = all.filter((n) => LOST.includes(n.status));
  const rows = lostOnly ? lost : all;
  return (
    <Card title={t("project.notices.history")}>
      <div className="space-y-3 text-sm" data-testid="notice-history">
        <ReadState lecture={notices} quoi={t("project.notices.reading")} />
        {lost.length > 0 && (
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={lostOnly} onChange={(event) => setLostOnly(event.target.checked)} />
            {t("project.notices.lostOnly", { n: lost.length })}
          </label>
        )}
        {notices.data && all.length === 0 && <Empty>{t("project.notices.nothingYet")}</Empty>}
        {rows.length > 0 && (
          <div className="overflow-x-auto">
            <Table>
              <THead>
                <TR>
                  <TH>{t("project.notices.col.when")}</TH>
                  <TH>{t("project.notices.col.event")}</TH>
                  <TH>{t("project.notices.col.subject")}</TH>
                  <TH>{t("project.notices.col.destination")}</TH>
                  <TH>{t("project.notices.col.outcome")}</TH>
                </TR>
              </THead>
              <TBody>
                {rows.map((n) => (
                  <TR key={n.id} data-testid={`notice-${n.id}`}>
                    <TD className="whitespace-nowrap">{relative(n.created_at)}</TD>
                    <TD>{labelOf(n.event)}</TD>
                    <TD>
                      {n.url ? (
                        <a href={n.url} className="underline">
                          {n.title}
                        </a>
                      ) : (
                        n.title
                      )}
                      {n.line && <span className="block text-xs text-ink-muted">{n.line}</span>}
                    </TD>
                    <TD>{n.destination || "—"}</TD>
                    <TD>
                      <Badge tone={STATUS[n.status].tone}>{t(STATUS[n.status].word)}</Badge>
                      {n.error && (
                        <span className="block text-xs text-ink-muted">
                          {t("project.notices.attempts", { n: n.attempts, error: n.error })}
                        </span>
                      )}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </div>
        )}
      </div>
    </Card>
  );
}

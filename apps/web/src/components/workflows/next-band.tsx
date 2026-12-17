// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { LEGENDE } from "@/components/ui";
import { type NextToDo, requestWorkflows } from "@/components/workflows/board";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";

/** How many lines a group of the band lists before it says how many more there are. */
export const BAND_LINES = 5;

/**
 * What to do next, for the person reading the board (ADR 0308 §5): the requests that wait for them in every
 * workflow of the project, the tickets ready to start (never started, nothing open blocks them) and the failed
 * ones, each line a link to its work item. An empty band says there is nothing to do.
 */
export function NextBand({
  slug,
  next,
  pendingError,
}: {
  slug: string;
  next: NextToDo;
  /** The requests addressed to the reader could not be read: the band says so instead of "nothing". */
  pendingError: boolean;
}) {
  const { t } = useMessages();
  const href = (id: string) => `/p/${slug}/items/${id}`;
  // Where the requests sit: the workflow counters below count their own workflow only.
  const where = requestWorkflows(next.requests);
  const empty = next.requests.length + next.ready.length + next.failed.length === 0;
  return (
    <section
      aria-label={t("board.next.title")}
      className="raised border border-line border-l-2 border-l-primary p-3 text-sm"
      data-testid="board-next"
    >
      <h2 className={cn(LEGENDE, "mb-1")}>
        {t("board.next.title")}
      </h2>
      {empty && !pendingError ? (
        <p className="text-ink-muted" data-testid="board-next-empty">
          {t("board.next.nothing")}
        </p>
      ) : (
        <div className="flex flex-wrap gap-x-8 gap-y-3">
          {(next.requests.length > 0 || pendingError) && (
            <Group
              testId="board-next-requests"
              title={requestsTitle(next.requests.length, where, t)}
              note={pendingError ? t("board.next.requestsUnreadable") : undefined}
              lines={next.requests.map((request) => (
                <Link key={request.id} href={`${href(request.workItemId)}#decision`}>
                  {request.key && <span className="font-mono">{request.key}</span>} {request.what}
                </Link>
              ))}
            />
          )}
          {next.ready.length > 0 && (
            <Group
              testId="board-next-ready"
              title={
                next.ready.length === 1
                  ? t("board.next.readyOne")
                  : t("board.next.readyMany", { count: next.ready.length })
              }
              lines={next.ready.map((item) => (
                <Link key={item.id} href={href(item.id)}>
                  <span className="font-mono">{item.tracker_key}</span> {item.title}
                </Link>
              ))}
            />
          )}
          {next.failed.length > 0 && (
            <Group
              testId="board-next-failed"
              title={
                next.failed.length === 1
                  ? t("board.next.failedOne")
                  : t("board.next.failedMany", { count: next.failed.length })
              }
              lines={next.failed.map((item) => (
                <Link key={item.id} href={href(item.id)}>
                  <span className="font-mono">{item.tracker_key}</span> {item.title}
                </Link>
              ))}
            />
          )}
        </div>
      )}
    </section>
  );
}

/** "1 request waits for you, in review": where they sit, since each workflow's counter counts its own alone. */
function requestsTitle(count: number, where: string[], t: ReturnType<typeof useMessages>["t"]): string {
  const workflows = where.join(", ");
  if (where.length === 0)
    return count === 1 ? t("board.next.requestsOne") : t("board.next.requestsMany", { count });
  return count === 1
    ? t("board.next.requestsOneIn", { workflows })
    : t("board.next.requestsManyIn", { count, workflows });
}

function Group({
  testId,
  title,
  note,
  lines,
}: {
  testId: string;
  title: string;
  note?: string;
  lines: ReactNode[];
}) {
  const { t } = useMessages();
  const shown = lines.slice(0, BAND_LINES);
  return (
    <div data-testid={testId} className="min-w-0">
      <p className="font-medium">{title}</p>
      {note && <p className="text-xs text-danger-text">{note}</p>}
      {shown.length > 0 && (
        <ul className="mt-1 space-y-1">
          {shown.map((line, index) => (
            <li key={index} className="truncate">
              {line}
            </li>
          ))}
        </ul>
      )}
      {lines.length > shown.length && (
        <p className="mt-1 text-xs text-ink-muted">
          {t("board.next.more", { count: lines.length - shown.length })}
        </p>
      )}
    </div>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Badge, Button, Empty, ErrorNote, ReadState, type Tone } from "@/components/ui";
import { api } from "@/lib/api";
import { relative, usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import { automationGestures } from "@/lib/spaces";
import type { SpaceAutomation, SpaceAutomationState } from "@/lib/types";

const STATE_TONES: Record<SpaceAutomationState, Tone> = {
  active: "ok",
  paused: "neutral",
  failing: "failed",
  stopped: "warn",
};

const OUTCOME_TONES: Record<NonNullable<SpaceAutomation["last_run"]>["outcome"], Tone> = {
  running: "running",
  succeeded: "succeeded",
  failed: "failed",
  stopped: "neutral",
};

/** The query key of what runs in the person's name: the overview's count and the tab's list read it. */
export const automationsKey = (org: string) => ["my-space-automations", org] as const;

/**
 * Everything that runs in the person's name, as one list (ADR 0348 §8): a recipe, a task subscription or an event
 * rule, each with its trigger as a sentence, its last run, its month's spend and its state, failing ones said so; and
 * pause, resume and delete. `readOnly` (a frozen space) keeps the list and takes the gestures away.
 */
export function SpaceAutomations({
  org,
  readOnly = false,
  limit,
}: {
  org: string;
  readOnly?: boolean;
  /** Show at most this many, and no "more" (the overview). */
  limit?: number;
}) {
  const { t } = useMessages();
  const list = useInfiniteQuery({
    queryKey: [...automationsKey(org), limit ?? "all"],
    queryFn: ({ pageParam }) => api.mySpaceAutomations(org, { cursor: pageParam, limit: limit ?? 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    enabled: !!org,
  });
  const rows = (list.data?.pages ?? []).flatMap((page) => page.items ?? []);
  if (!list.data) return <ReadState lecture={list} quoi={t("shell.space.automationsReading")} />;
  if (rows.length === 0)
    return (
      <Empty icon={CalendarClock} hue={1}>
        {t("shell.space.automationsNone")}
      </Empty>
    );
  return (
    <div className="space-y-3">
      <ul className="divide-y divide-line rounded-md border border-line" data-testid="space-automations">
        {rows.slice(0, limit ?? rows.length).map((row) => (
          <AutomationRow key={row.id} org={org} row={row} readOnly={readOnly} />
        ))}
      </ul>
      {limit === undefined && list.hasNextPage && (
        <Button size="sm" onClick={() => void list.fetchNextPage()} disabled={list.isFetchingNextPage}>
          {t("shell.space.more")}
        </Button>
      )}
    </div>
  );
}

function AutomationRow({ org, row, readOnly }: { org: string; row: SpaceAutomation; readOnly: boolean }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const gestures = automationGestures(row);
  const refresh = () =>
    Promise.all([
      client.invalidateQueries({ queryKey: automationsKey(org) }),
      client.invalidateQueries({ queryKey: ["my-space", org] }),
    ]);

  async function act(gesture: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await gesture();
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("shell.space.refused"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="space-y-2 p-3" data-testid={`space-automation-${row.id}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <p className="flex flex-wrap items-center gap-2 text-sm">
            <Link href={row.open_path} className="font-medium text-ink" data-verbatim>
              {row.title}
            </Link>
            <span className="text-xs text-ink-muted">{t(`shell.space.kind.${row.kind}`)}</span>
            <Badge tone={STATE_TONES[row.state]} data-testid="automation-state">
              {t(`shell.space.state.${row.state}`)}
            </Badge>
          </p>
          {/* The API says the trigger as a sentence in the caller's language (ADR 0338). */}
          <p className="text-sm text-ink-muted">{row.trigger}</p>
          {row.state_detail && (row.state === "failing" || row.state === "stopped") && (
            <p className="text-xs text-failed-ink" data-testid="automation-detail">
              {row.state_detail}
            </p>
          )}
          <p className="flex flex-wrap gap-x-3 text-xs text-ink-muted">
            {row.last_run ? (
              <span data-testid="automation-last-run">
                {t("shell.space.lastRun", { when: relative(row.last_run.at) })}{" "}
                <Badge variant="plain" tone={OUTCOME_TONES[row.last_run.outcome]}>
                  {t(`shell.space.outcome.${row.last_run.outcome}`)}
                </Badge>
              </span>
            ) : (
              <span>{t("shell.space.neverRan")}</span>
            )}
            {row.next_run_at && <span>{t("shell.space.nextRun", { when: relative(row.next_run_at) })}</span>}
            <span className="font-mono tabular-nums">{t("shell.space.monthSpent", { amount: usd(row.month_spent_usd) })}</span>
          </p>
        </div>
        {!readOnly && (
          <div className="flex flex-wrap gap-2">
            {gestures.pause && (
              <Button size="sm" disabled={busy} onClick={() => void act(() => api.pauseMySpaceAutomation(org, row.id))}>
                {t("shell.space.pause")}
              </Button>
            )}
            {gestures.resume && (
              <Button size="sm" disabled={busy} onClick={() => void act(() => api.resumeMySpaceAutomation(org, row.id))}>
                {t("shell.space.resume")}
              </Button>
            )}
            {gestures.remove && (
              <ConfirmedGesture
                tonDuBouton="danger"
                disabled={busy}
                question={t("shell.space.deleteQuestion", { title: row.title })}
                confirmer={t("shell.space.delete")}
                action={async () => {
                  await api.deleteMySpaceAutomation(org, row.id);
                }}
                onDone={() => void refresh()}
              >
                {t("shell.space.delete")}
              </ConfirmedGesture>
            )}
          </div>
        )}
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
    </li>
  );
}

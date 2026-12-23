// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { MY_ARTIFACTS_KEY } from "@/components/ask/artifact-keys";
import { attentionWords, lastRunWords, nextRunWords, type Scheduled } from "@/components/person-artifacts/automation-words";
import { assistantsApi, type ArtifactHead } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { Column, COLUMN_ROWS } from "./home-columns";

/** Read in one request, so that what asks for the person comes first among them, not only among the last written. */
const ASKED = 25;

type Automation = ArtifactHead & { schedule: Scheduled };

/**
 * The person's automations for the home (S108-04): those that ask something of them, then the next to run. Empty
 * while it loads, when they have none and when the read fails: the block is then absent, never an error on the home.
 */
export function useMyAutomations(): Automation[] {
  const list = useQuery({
    queryKey: [...MY_ARTIFACTS_KEY, "home"],
    queryFn: () => assistantsApi.myArtifacts({ scheduled: true, limit: ASKED }),
    retry: false,
  });
  if (list.error) return [];
  const rows = (list.data?.items ?? []).filter((head): head is Automation => Boolean(head.schedule));
  const rank = (a: Automation) => (a.schedule.attention ? 0 : 1);
  const next = (a: Automation) => (a.schedule.next_run_at ? Date.parse(a.schedule.next_run_at) : Number.MAX_SAFE_INTEGER);
  return rows.sort((a, b) => rank(a) - rank(b) || next(a) - next(b)).slice(0, COLUMN_ROWS);
}

export function AutomationsColumn({ rows }: { rows: Automation[] }) {
  const messages = useMessages();
  const { t } = messages;
  return (
    <Column id="home-col-automations" title={t("home.col.automations")} allHref="/artifacts?tab=automations">
      <ul className="space-y-0.5">
        {rows.map((head) => {
          const attention = attentionWords(messages, head.schedule);
          const next = nextRunWords(messages, head.schedule);
          return (
            <li key={head.id}>
              <Link href={`/artifacts/${encodeURIComponent(head.id)}`} className="block min-w-0 rounded px-2 py-1.5 no-underline hover:bg-surface-muted pointer-coarse:min-h-11">
                <span className="block truncate text-sm text-ink" data-verbatim>
                  {head.title || head.name}
                </span>
                <span className="block text-xs text-ink-muted">{head.schedule.state === "on" ? t("home.col.automationNext", { when: next }) : next}</span>
                <span className="block text-xs text-ink-muted">{t("home.col.automationLast", { outcome: lastRunWords(messages, head.schedule) })}</span>
                {attention && <span className="block text-xs text-ink">{attention}</span>}
              </Link>
            </li>
          );
        })}
      </ul>
    </Column>
  );
}

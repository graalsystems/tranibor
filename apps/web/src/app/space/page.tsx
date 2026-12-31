// SPDX-License-Identifier: Apache-2.0
"use client";

import { CalendarClock, MessageSquareText, Wallet, Activity } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { SpaceAutomations } from "@/components/space/automations";
import { LeavingNotice, useMySpace } from "@/components/space/my-space";
import { SpaceRuns } from "@/components/space/runs";
import { SpaceWaiting } from "@/components/space/waiting";
import { Card, Stat } from "@/components/ui";
import { usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { spaceTabPath } from "@/lib/spaces";

/** The overview shows this many automations and runs; their tabs hold the rest. */
const OVERVIEW_ROWS = 5;

/**
 * My space's overview (ADR 0348, "What the person sees"): what waits for the person, this month's spend against the
 * cap, what runs in their name, the latest runs, and what becomes of it all if they leave. When the organisation
 * accepted it, the person reads that their web searches may go to an engine that may reuse them (ADR 0386). `?proposal=<id>` is where the waiting list sends a proposal one
 * of their event rules filed: it is answered in the band.
 */
function Overview() {
  const { t } = useMessages();
  const { org } = useSession();
  const proposal = useSearchParams().get("proposal");
  const space = useMySpace(org).data;
  const counts = space?.counts;
  const month = space?.month;
  return (
    <div className="space-y-6">
      <SpaceWaiting org={org} proposal={proposal} />
      {space?.policy.search_may_reuse_queries && (
        <p className="text-sm text-ink-muted" data-testid="space-search-reuse">
          {t("shell.space.searchReuse")}
        </p>
      )}
      {counts && month && (
        <div className="grid grid-cols-2 border border-line md:grid-cols-4" data-testid="space-counts">
          <div className="p-5">
            <Stat
              value={usd(month.spent_usd)}
              label={month.cap_usd === null ? t("shell.space.statMonth") : t("shell.space.statMonthCap", { cap: usd(month.cap_usd) })}
              icon={Wallet}
              hue={7}
            />
          </div>
          <div className="border-l border-line p-5">
            <Stat value={counts.automations_active} label={t("shell.space.statAutomations")} icon={CalendarClock} hue={1} />
          </div>
          <div className="border-t border-line p-5 md:border-t-0 md:border-l">
            <Stat value={counts.runs_open} label={t("shell.space.statRunsOpen")} icon={Activity} hue={5} />
          </div>
          <div className="border-t border-l border-line p-5 md:border-t-0">
            <Stat value={counts.discussions} label={t("shell.space.statDiscussions")} icon={MessageSquareText} hue={2} />
          </div>
        </div>
      )}
      <Card
        title={t("shell.space.automationsTitle")}
        action={
          <Link href={spaceTabPath("automations")} className="text-xs text-ink-muted hover:text-ink">
            {t("shell.space.seeAll")}
          </Link>
        }
      >
        <SpaceAutomations org={org} limit={OVERVIEW_ROWS} />
      </Card>
      <Card
        title={t("shell.space.recentRuns")}
        action={
          <Link href={spaceTabPath("runs")} className="text-xs text-ink-muted hover:text-ink">
            {t("shell.space.seeAll")}
          </Link>
        }
      >
        <SpaceRuns org={org} limit={OVERVIEW_ROWS} />
      </Card>
      <LeavingNotice />
    </div>
  );
}

export default function SpaceOverviewPage() {
  return (
    <Suspense>
      <Overview />
    </Suspense>
  );
}

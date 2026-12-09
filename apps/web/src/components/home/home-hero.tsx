// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useWaiting } from "@/components/ask/waiting";
import { AskStart, firstName } from "@/components/ask/ask-start";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { focusOfChoice, EVERYTHING_VALUE, ScopeChip } from "./scope-chip";

/** How often the number of agents at work is read again. */
export const IN_FLIGHT_REFRESH_MS = 30_000;

/** What is going on, in one line: what waits for the person, how many agents work; parts at zero are left out. */
export function SummaryLine({ org }: { org: string }) {
  const { t } = useMessages();
  const waiting = useWaiting(org);
  // The key the Activity page and the status bar share when nothing narrows the list.
  const activity = useQuery({
    queryKey: ["activity", org, {}],
    queryFn: () => api.activity(org),
    refetchInterval: IN_FLIGHT_REFRESH_MS,
  });
  const loaded = waiting.data !== undefined || activity.data !== undefined;
  if (!loaded) return <p className="min-h-6" aria-hidden />;
  const count = waiting.data?.count ?? 0;
  const agents = activity.data?.in_flight.length ?? 0;
  const parts: string[] = [];
  if (count > 0)
    parts.push(
      count === 1
        ? t("home.summary.waitingOne")
        : t("home.summary.waitingMany", { count }),
    );
  if (agents > 0)
    parts.push(
      agents === 1
        ? t("home.summary.agentsOne")
        : t("home.summary.agentsMany", { count: agents }),
    );
  return (
    <p
      className="text-center text-base text-ink-muted"
      data-testid="home-summary"
    >
      {parts.length > 0 ? parts.join(" · ") : t("home.summary.quiet")}
    </p>
  );
}

/**
 * The top of the home: the greeting (the page's one `h1`), the summary line, and the composer as the page's
 * visual centre, with a scope chip and the questions computed from the person's state.
 */
export function HomeHero() {
  const { t } = useMessages();
  const { me, org } = useSession();
  const [scope, setScope] = useState(EVERYTHING_VALUE);
  const name = firstName(me);
  return (
    <section aria-labelledby="home-title" className="space-y-6 pt-4 sm:pt-10">
      <div className="space-y-2">
        <h1
          id="home-title"
          className="text-center text-3xl tracking-tight text-ink sm:text-4xl"
        >
          {name ? t("home.hello", { name }) : t("home.helloAnonymous")}
        </h1>
        <SummaryLine org={org} />
      </div>
      <AskStart
        variant="hero"
        focus={focusOfChoice(scope)}
        controls={<ScopeChip org={org} value={scope} onChange={setScope} />}
      />
    </section>
  );
}

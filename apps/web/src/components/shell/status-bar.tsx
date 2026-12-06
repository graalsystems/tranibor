// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { EditionFooterLine, FooterText, DEFAULT_FOOTER_TEXT } from "@/components/edition";
import { useGlobalSearch } from "@/components/search/global-search";
import { useServedTheme } from "@/components/served-theme";
import { api, ApiError } from "@/lib/api";
import { eur } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** How often the agent count is read again; the Activity page polls faster while it is open. */
const REFRESH_MS = 30_000;

type Health = "ok" | "down" | "checking";

const DOT: Record<Health, string> = {
  ok: "bg-ok",
  down: "bg-danger",
  checking: "bg-ink-subtle",
};

/**
 * The footer, as a thin status bar: whether the API answers, how many agents work, what the month has
 * cost; on the right, the search shortcut, the version and the publisher's line.
 *
 * The attribution line stays here and a theme cannot remove it (ADR 0048, ADR 0064). The theme's own
 * sentence is shown only when it differs from the default one. Without a session nothing is queried.
 */
export function StatusBar() {
  const { t } = useMessages();
  const { me, org } = useSession();
  const { openSearch } = useGlobalSearch();
  const themeText = useServedTheme().footer?.text;
  const signedIn = !!me;

  const edition = useQuery({
    queryKey: ["edition"],
    queryFn: () => api.edition(),
    staleTime: Infinity,
    retry: false,
    enabled: signedIn,
  });
  const activity = useQuery({
    queryKey: ["activity", org, {}],
    queryFn: () => api.activity(org, {}),
    refetchInterval: REFRESH_MS,
    retry: false,
    enabled: signedIn,
  });
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
    enabled: signedIn,
  });

  // A refusal (403) means the API answered; only a failure to answer counts as unreachable.
  const unanswered = (error: unknown) => error !== null && !(error instanceof ApiError);
  const health: Health =
    unanswered(edition.error) || unanswered(activity.error)
      ? "down"
      : edition.isSuccess || activity.isSuccess
        ? "ok"
        : "checking";
  const working = activity.data?.in_flight.length ?? 0;
  const month = (projects.data?.items ?? []).reduce((n, p) => n + (p.stats?.cost_month_eur ?? 0), 0);
  const version = edition.data?.version;
  const revision = edition.data?.build?.revision;
  const showThemeText = themeText !== undefined && themeText !== DEFAULT_FOOTER_TEXT;

  return (
    // No live region and no label: the bar is read every 30 s, and announcing "Operational" each time would be noise;
    // the footer (`contentinfo`) already names the place, and a "Status" label would collide with the pages' own.
    <div
      className="flex w-full flex-wrap items-center gap-x-5 gap-y-1 text-xs text-ink-muted"
    >
      {signedIn && (
        <span className="inline-flex items-center gap-1.5 whitespace-nowrap" data-testid="status-health">
          <span aria-hidden data-testid="status-dot" data-health={health} className={`size-1.5 rounded-full ${DOT[health]}`} />
          <span className="font-medium">
            {health === "ok"
              ? t("statusbar.operational")
              : health === "down"
                ? t("statusbar.unreachable")
                : t("statusbar.checking")}
          </span>
        </span>
      )}
      {signedIn && activity.isSuccess && (
        <Link href="/activity" data-testid="status-agents" className="hidden whitespace-nowrap hover:text-ink hover:underline sm:inline">
          {working === 0
            ? t("statusbar.agentsNone")
            : t(working === 1 ? "statusbar.agentsOne" : "statusbar.agentsMany", { count: working })}
        </Link>
      )}
      {signedIn && projects.isSuccess && month > 0 && (
        <Link href="/costs" data-testid="status-spend" className="hidden whitespace-nowrap hover:text-ink hover:underline sm:inline">
          {t("statusbar.spend", { amount: eur(month) })}
        </Link>
      )}
      {showThemeText && <FooterText />}
      <span className="ml-auto inline-flex flex-wrap items-center gap-x-4 gap-y-1">
        {signedIn && (
          <button
            type="button"
            onClick={openSearch}
            aria-haspopup="dialog"
            aria-keyshortcuts="Control+K /"
            className="hidden items-center gap-1.5 whitespace-nowrap hover:text-ink sm:inline-flex"
          >
            <kbd className="rounded border border-line px-1 font-mono text-[10px] leading-4">Ctrl K</kbd>
            {t("statusbar.searchHint")}
          </button>
        )}
        {signedIn && version && (
          <span
            data-testid="status-version"
            className="hidden whitespace-nowrap sm:inline"
            title={revision ? t("statusbar.versionTitleBuild", { version, revision }) : t("statusbar.versionTitle", { version })}
          >
            v{version}
          </span>
        )}
        {/* The publisher is named here, and only here (ADR 0048). A theme cannot remove this line. */}
        <EditionFooterLine />
      </span>
    </div>
  );
}

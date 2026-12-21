// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Alert, Tabs, tabClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { capShare, SPACE_PATH, SPACE_TABS, spaceTabPath, type SpaceTab } from "@/lib/spaces";
import type { MySpace } from "@/lib/types";

/** The caller's space in the organisation (`getMySpace`): one read for the header, the banner and the overview. */
export function useMySpace(org: string) {
  return useQuery({
    queryKey: ["my-space", org],
    queryFn: () => api.mySpace(org),
    enabled: !!org,
  });
}

/** Whether nothing may be changed in the space: its member left the organisation (ADR 0348 §10). */
export function isFrozen(space: Pick<MySpace, "state"> | undefined): boolean {
  return space?.state === "frozen";
}

/** The tab a path is on: `/space` is the overview, `/space/<tab>` the others. */
export function tabOf(pathname: string): SpaceTab {
  const below = pathname.slice(SPACE_PATH.length).split("/").filter(Boolean)[0];
  return SPACE_TABS.find((tab) => tab === below) ?? "overview";
}

/** The tabs of My space: links, each a page (not an ARIA tablist). */
export function SpaceTabs() {
  const { t } = useMessages();
  const current = tabOf(usePathname() ?? SPACE_PATH);
  return (
    <Tabs aria-label={t("shell.space.tabs")} data-testid="space-tabs">
      {SPACE_TABS.map((tab) => (
        <Link
          key={tab}
          href={spaceTabPath(tab)}
          aria-current={tab === current ? "page" : undefined}
          className={tabClasses(tab === current)}
        >
          {t(`shell.space.tab.${tab}`)}
        </Link>
      ))}
    </Tabs>
  );
}

/** A frozen space reads, and changes nothing: nothing of it runs, and its content is erased after the retention. */
export function FrozenBanner({ space }: { space: MySpace | undefined }) {
  const { t } = useMessages();
  if (!isFrozen(space)) return null;
  return (
    <div data-testid="space-frozen">
      <Alert tone="warn" title={t("shell.space.frozenTitle")}>
        {t("shell.space.frozenBody")}
      </Alert>
    </div>
  );
}

/** This month's spend against the cap per person, in words and as a bar; no bar without a cap. */
export function MonthAgainstCap({ month }: { month: MySpace["month"] }) {
  const { t } = useMessages();
  const share = capShare(month.spent_usd, month.cap_usd);
  return (
    <div className="space-y-1.5" data-testid="space-month">
      <p className="font-mono text-sm tabular-nums text-ink">
        {month.cap_usd === null
          ? t("shell.space.monthNoCap", { spent: usd(month.spent_usd) })
          : t("shell.space.monthOfCap", { spent: usd(month.spent_usd), cap: usd(month.cap_usd) })}
      </p>
      {share !== null && (
        <div
          role="meter"
          aria-label={t("shell.space.monthMeter")}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(share * 100)}
          className="h-1.5 w-48 overflow-hidden rounded-pill bg-surface-muted"
        >
          <div
            className={share >= 1 ? "h-full bg-failed" : share >= 0.8 ? "h-full bg-warn" : "h-full bg-primary"}
            style={{ width: `${Math.round(share * 100)}%` }}
          />
        </div>
      )}
    </div>
  );
}

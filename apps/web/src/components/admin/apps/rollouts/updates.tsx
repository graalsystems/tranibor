// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The customers of an app moved from one version to the next (S112-44, ADR 0393, ADR 0396): who is on what,
 * the latest update, and the next one.
 */
import { keepPreviousData, useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import type { AppRolloutStart, AppRolloutStep } from "@tranibor/contracts/api";
import { Empty, ReadState, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { orgAppApi } from "@/lib/apps/api";
import { useMessages } from "@/lib/i18n";
import { keyNames, useLiveRefresh } from "@/lib/live";
import { nextCursor } from "@/lib/paging";
import { Customers } from "./customers";
import { isOpen, Run } from "./run";

/** The page reads again this often: an update moves without the person reading it. */
const AGAIN_MS = 30_000;

export function Updates({ org, asked }: { org: string; asked: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [picked, setPicked] = useState(asked);
  const catalogue = useQuery({ queryKey: ["apps", org, "installable"], queryFn: () => orgAppApi.installable(org) });
  const edition = useQuery({ queryKey: ["edition"], queryFn: api.edition });
  const apps = (catalogue.data?.items ?? []).map((a) => ({ ...a, id: `${a.plugin}/${a.app}` }));
  const app = picked || (apps[0]?.id ?? "");
  const installed = apps.find((a) => a.id === app)?.version ?? "";

  const list = useInfiniteQuery({
    queryKey: ["apps", org, "rollouts", "customers", app],
    queryFn: ({ pageParam }) => orgAppApi.installations(org, { app, cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    placeholderData: keepPreviousData,
    refetchInterval: AGAIN_MS,
    enabled: Boolean(app),
  });
  const runs = useQuery({
    queryKey: ["apps", org, "rollouts", "list"],
    queryFn: () => orgAppApi.rollouts(org, { limit: 100 }),
    refetchInterval: AGAIN_MS,
  });
  const ofApp = (runs.data?.items ?? []).filter((r) => r.app === app && r.id);
  const latest = ofApp[0]?.id;
  const one = useQuery({
    queryKey: ["apps", org, "rollouts", "one", latest],
    queryFn: () => orgAppApi.rollout(org, latest!),
    refetchInterval: AGAIN_MS,
    enabled: Boolean(latest),
  });
  // `tranibor.app.rollout_updated` on the organisation's stream brings the answer before the thirty seconds.
  useLiveRefresh(api.activityStreamPath(org), keyNames("rollouts"), ["tranibor.app.rollout_updated"]);

  if (!catalogue.data) return <ReadState lecture={catalogue} quoi={t("appsRollouts.reading")} />;
  if (!app) return <Empty>{t("appsRollouts.none")}</Empty>;

  const rollout = one.data;
  const rows = (list.data?.pages ?? []).flatMap((page) => page.items);
  const counts = (list.data?.pages[0]?.versions ?? []).filter((v) => v.app === app);
  const fleet = edition.data ? (edition.data.features ?? []).includes("app_fleet") : undefined;
  // The newest step of each customer: the latest run read customer by customer, then the earlier ones.
  const last = new Map<string, AppRolloutStep>();
  for (const run of [rollout, ...ofApp])
    for (const step of run?.steps ?? []) if (!last.has(step.installation)) last.set(step.installation, step);

  async function start(body: AppRolloutStart) {
    const answer = await orgAppApi.startRollout(org, body);
    if (!body.dry_run) await client.invalidateQueries({ queryKey: ["apps", org] });
    return answer;
  }

  return (
    <div className="space-y-4">
      <header className="space-y-2 text-sm">
        <p>
          <Link href="/admin/apps" className="underline">
            {t("appsRollouts.adminApps")}
          </Link>
        </p>
        {apps.length > 1 && (
          <Select
            className="w-auto"
            aria-label={t("appsRollouts.app")}
            value={app}
            onChange={(event) => setPicked(event.target.value)}
          >
            {apps.map((each) => (
              <option key={each.id} value={each.id}>
                {each.display}
              </option>
            ))}
          </Select>
        )}
        <p className="text-base" data-testid="rollout-versions">
          {counts.map((v, index) => (
            <span key={v.version}>
              {v.installations === 1
                ? t("appsRollouts.onOne", { version: v.version })
                : t("appsRollouts.on", { n: v.installations, version: v.version })}
              {index < counts.length - 1 ? ", " : ". "}
            </span>
          ))}
          {installed && <span>{t("appsRollouts.installed", { version: installed })}</span>}
        </p>
      </header>

      {/* A failed reading says so; the earlier answer stays on the page. */}
      {(runs.error || one.error) && <ReadState lecture={runs.error ? runs : one} quoi={t("appsRollouts.reading")} />}
      {rollout && (
        <Run
          org={org}
          rollout={rollout}
          fleet={fleet}
          onStart={start}
          onChanged={() => void client.invalidateQueries({ queryKey: ["apps", org] })}
        />
      )}

      {!list.data ? (
        <ReadState lecture={list} quoi={t("appsAdmin.reading")} />
      ) : rows.length === 0 ? (
        <Empty>{t("appsRollouts.none")}</Empty>
      ) : (
        <Customers
          key={app}
          app={app}
          installed={installed}
          versions={[...new Set([installed, ...counts.map((v) => v.version)].filter(Boolean))]}
          rows={rows}
          more={{ hasMore: list.hasNextPage, loading: list.isFetchingNextPage, load: () => list.fetchNextPage() }}
          last={last}
          open={Boolean(rollout && isOpen(rollout))}
          fleet={fleet}
          onStart={start}
        />
      )}
    </div>
  );
}

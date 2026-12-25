// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Badge, Card, type Tone } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { nextCursor, useEveryPage } from "@/lib/paging";
import { listSkillShareRequests } from "@/lib/scoped-skills-api";
import { useSession } from "@/lib/session";
import type { SkillShareRequest, SkillShareStatus } from "@tranibor/contracts/api";

export const SHARE_STATUS: Record<SkillShareStatus, { word: MessageKey; tone: Tone }> = {
  pending: { word: "agents.own.status.pending", tone: "waiting" },
  accepted: { word: "agents.own.status.accepted", tone: "ok" },
  refused: { word: "agents.own.status.refused", tone: "danger" },
  withdrawn: { word: "agents.own.status.withdrawn", tone: "neutral" },
};

/** Where a request shares to, in words. */
export function useWhere() {
  const { t } = useMessages();
  return (request: Pick<SkillShareRequest, "scope" | "project">) =>
    request.scope === "org"
      ? t("agents.own.whereOrg")
      : t("agents.own.whereProject", { project: request.project ?? "" });
}

export const shareRequestHref = (id: string) => `/skills/requests/${encodeURIComponent(id)}`;

/**
 * The requests to share a skill: those the person may decide, then their own with what became of them. Nothing
 * while there is none.
 */
export function ShareRequests() {
  const { t } = useMessages();
  const { org } = useSession();
  const where = useWhere();
  const requests = useInfiniteQuery({
    queryKey: ["skill-shares", org],
    queryFn: ({ pageParam }) => listSkillShareRequests(org, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    enabled: !!org,
  });
  useEveryPage(requests);
  const all = requests.data?.pages.flatMap((page) => page.items ?? []) ?? [];
  if (all.length === 0) return null;
  const toDecide = all.filter((each) => each.may_decide && each.status === "pending");
  const yours = all.filter((each) => !toDecide.includes(each));
  return (
    <Card title={t("agents.own.requests")}>
      <div className="space-y-3 text-sm" data-testid="share-requests">
        {(
          [
            ["agents.own.toDecide", toDecide],
            ["agents.own.yours", yours],
          ] as const
        ).map(
          ([title, rows]) =>
            rows.length > 0 && (
              <section key={title} aria-label={t(title)} className="space-y-1">
                <h3 className="text-xs font-medium text-ink-muted">{t(title)}</h3>
                <ul className="divide-y divide-line">
                  {rows.map((each) => (
                    <li key={each.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
                      {each.status === "pending" ? (
                        <Link
                          href={shareRequestHref(each.id)}
                          className="inline-flex min-w-0 items-center break-all underline pointer-coarse:min-h-11"
                          data-verbatim
                        >
                          {each.skill_name} v{each.version}
                        </Link>
                      ) : (
                        <span className="break-all" data-verbatim>
                          {each.skill_name} v{each.version}
                        </span>
                      )}
                      <span className="text-ink-muted">
                        {t("agents.own.askedBy", { who: each.asked_by ?? t("agents.own.someone") })} · {where(each)}
                      </span>
                      <Badge tone={SHARE_STATUS[each.status].tone} dot={false}>
                        {t(SHARE_STATUS[each.status].word)}
                      </Badge>
                      {each.reason && <span className="w-full break-words text-ink-muted">{each.reason}</span>}
                    </li>
                  ))}
                </ul>
              </section>
            ),
        )}
      </div>
    </Card>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { use } from "react";
import { Status, propose } from "@/components/actions/status";
import { ImportedBadge } from "@/components/imported-badge";
import { Button, Card, Empty, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";

/** The project's governed actions: proposed, decided, executed, and what has been undone. */
export default function ProjectActionsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { t } = useMessages();
  const actions = useInfiniteQuery({
    queryKey: ["actions", slug],
    queryFn: ({ pageParam }) =>
      api.projectActions(slug, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const rows = actions.data?.pages.flatMap((page) => page.items);
  if (actions.error) return <ErrorNote>{String(actions.error)}</ErrorNote>;
  return (
    <Card title={t("project.actions.title")}>
      {!actions.data ? (
        <p className="text-sm text-ink-muted">{t("project.actions.reading")}</p>
      ) : rows?.length === 0 ? (
        <Empty title={t("project.actions.noneTitle")}>
          {t("project.actions.none")}
        </Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="actions">
            <thead className="text-left text-xs text-ink-muted">
              <tr>
                <th className="py-1 font-normal">
                  {t("project.actions.action")}
                </th>
                <th className="py-1 font-normal">
                  {t("project.actions.status")}
                </th>
                <th className="py-1 font-normal">
                  {t("project.actions.proposedBy")}
                </th>
                <th className="py-1 font-normal">
                  {t("project.actions.effects")}
                </th>
              </tr>
            </thead>
            <tbody>
              {rows?.map((action) => (
                <tr key={action.id} className="border-t border-line">
                  <td className="py-2">
                    <Link
                      href={`/p/${slug}/actions/${action.id}`}
                      className="font-medium hover:underline"
                    >
                      {action.title}
                    </Link>
                    <ImportedBadge
                      imported={action.imported}
                      className="ml-2"
                    />
                    <span className="ml-2 text-xs text-ink-muted">
                      {action.created_at ? relative(action.created_at) : ""}
                    </span>
                  </td>
                  <td>
                    <Status statut={action.status} />
                  </td>
                  <td className="text-xs">{propose(action.proposed_by, t)}</td>
                  <td className="text-xs text-ink-muted">
                    {t("project.actions.done", {
                      done: (action.journal ?? []).filter(
                        (e) => e.status === "done",
                      ).length,
                      total: (action.effects ?? []).length,
                    })}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {actions.hasNextPage && (
            <div className="mt-3 flex justify-center">
              <Button
                size="sm"
                onClick={() => void actions.fetchNextPage()}
                disabled={actions.isFetchingNextPage}
              >
                {t("project.actions.more")}
              </Button>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

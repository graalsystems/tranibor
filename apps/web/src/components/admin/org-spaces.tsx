// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, Input, ReadState, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { relative, usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import type { SpaceState } from "@/lib/types";

/** One page of the table: the API pages it (ADR 0206), the console asks for the next. */
export const ORG_SPACES_PAGE = 50;

/**
 * Every member's space, as amounts and counts (ADR 0348 §7): whose it is, its state, this month's spend against the
 * cap, its active automations and its last activity. Never a title, a discussion, a run or a file: the API answers
 * none, and the table draws none. Searched by e-mail or name and filtered by state on the server.
 */
export function OrgSpacesCard({ org, canEdit }: { org: string; canEdit: boolean }) {
  const { t } = useMessages();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [state, setState] = useState<SpaceState | "">("");
  useEffect(() => {
    const wait = setTimeout(() => setQ(text.trim()), 250);
    return () => clearTimeout(wait);
  }, [text]);
  const list = useInfiniteQuery({
    queryKey: ["org-spaces", org, q, state],
    queryFn: ({ pageParam }) =>
      api.orgSpaces(org, { q: q || undefined, state: state || undefined, cursor: pageParam, limit: ORG_SPACES_PAGE }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    enabled: !!org && canEdit,
  });
  const rows = (list.data?.pages ?? []).flatMap((page) => page.items ?? []);
  return (
    <Card title={t("admin.spaces.tableTitle")} data-testid="org-spaces">
      {!canEdit ? (
        <p className="text-sm text-ink-muted">{t("admin.spaces.adminOnly")}</p>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-ink-muted">{t("admin.spaces.tableLead")}</p>
          <div className="flex flex-wrap items-end gap-3">
            <Input
              type="search"
              aria-label={t("admin.spaces.search")}
              placeholder={t("admin.spaces.search")}
              value={text}
              onChange={(event) => setText(event.target.value)}
              className="w-64"
            />
            <Select
              aria-label={t("admin.spaces.stateFilter")}
              className="w-auto"
              value={state}
              onChange={(event) => setState(event.target.value as SpaceState | "")}
            >
              <option value="">{t("admin.spaces.stateAny")}</option>
              <option value="active">{t("admin.spaces.state.active")}</option>
              <option value="frozen">{t("admin.spaces.state.frozen")}</option>
            </Select>
          </div>
          {!list.data ? (
            <ReadState lecture={list} quoi={t("admin.spaces.tableReading")} />
          ) : rows.length === 0 ? (
            <Empty>{q || state ? t("admin.spaces.noMatch") : t("admin.spaces.none")}</Empty>
          ) : (
            <div className="overflow-x-auto">
              <table data-testid="org-spaces-table">
                <thead>
                  <tr>
                    <th>{t("admin.spaces.member")}</th>
                    <th>{t("admin.spaces.stateColumn")}</th>
                    <th className="text-right">{t("admin.spaces.monthColumn")}</th>
                    <th className="text-right">{t("admin.spaces.automationsColumn")}</th>
                    <th>{t("admin.spaces.lastActivity")}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.user.id} data-testid="org-space-row">
                      <td>
                        <span className="block" data-verbatim>
                          {row.user.display_name}
                        </span>
                        <span className="block text-xs text-ink-muted" data-verbatim>
                          {row.user.email}
                        </span>
                      </td>
                      <td>
                        <Badge tone={row.state === "frozen" ? "warn" : "ok"}>{t(`admin.spaces.state.${row.state}`)}</Badge>
                      </td>
                      <td className="text-right font-mono tabular-nums">
                        {row.month_cap_usd === null
                          ? usd(row.month_spent_usd)
                          : t("admin.spaces.spentOfCap", { spent: usd(row.month_spent_usd), cap: usd(row.month_cap_usd) })}
                      </td>
                      <td className="text-right font-mono tabular-nums">{row.automations_active}</td>
                      <td className="whitespace-nowrap text-ink-muted">
                        {row.last_activity_at ? relative(row.last_activity_at) : t("admin.spaces.never")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {list.hasNextPage && (
            <Button size="sm" onClick={() => void list.fetchNextPage()} disabled={list.isFetchingNextPage}>
              {t("admin.spaces.more")}
            </Button>
          )}
        </div>
      )}
    </Card>
  );
}

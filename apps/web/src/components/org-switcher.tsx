// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import type { Org } from "@/lib/types";

const PAGE_SIZE = 50;

/**
 * The organisation switcher. With few organisations (`more` false) the session already holds them all
 * and a plain select lists them. With many, the server searches and pages (ADR 0206): the text goes to
 * `GET /orgs?q=`, "More" asks for the next page, and nothing is filtered in the browser. The current
 * organisation stays in the select even when the search does not return it.
 */
export function OrgSwitcher({
  org,
  orgs,
  more,
  onSelect,
}: {
  org: string;
  orgs: Org[];
  more: boolean;
  onSelect: (slug: string) => void;
}) {
  const { t } = useMessages();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const found = useInfiniteQuery({
    queryKey: ["org-switcher", q],
    enabled: more,
    queryFn: ({ pageParam }) =>
      api.orgs({ q: q || undefined, cursor: pageParam, limit: PAGE_SIZE }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const rows = more
    ? (found.data?.pages.flatMap((page) => page.items) ?? [])
    : orgs;
  const current = orgs.find((o) => o.slug === org);
  const listed =
    rows.some((o) => o.slug === org) || !current ? rows : [current, ...rows];

  // From 1280 px the header is one line: a long name is cut (whole in its title), and with the search beside it both
  // give way rather than widen the page.
  return (
    <div className="flex min-w-0 items-center gap-2">
      <label className="flex min-w-24 items-center gap-2">
        <span className={cn("text-ink-muted", more && "xl:sr-only 2xl:not-sr-only")}>
          {t("partsB.orgSwitcher.organisation")}
        </span>
        <Select
          aria-label={t("partsB.orgSwitcher.current")}
          value={org}
          onChange={(event) => onSelect(event.target.value)}
          title={listed.find((o) => o.slug === org)?.name}
          className="h-7 w-auto min-w-0 max-w-44 truncate font-mono 2xl:max-w-72"
        >
          {listed.map((o) => (
            <option key={o.slug} value={o.slug}>
              {o.name}
            </option>
          ))}
        </Select>
      </label>
      {more && (
        <>
          <form
            className="flex min-w-20 items-center gap-1"
            onSubmit={(event) => {
              event.preventDefault();
              setQ(text.trim());
            }}
          >
            <Input
              type="search"
              aria-label={t("partsB.orgSwitcher.find")}
              placeholder={t("partsB.orgSwitcher.find")}
              value={text}
              onChange={(event) => setText(event.target.value)}
              className="h-7 w-44 min-w-0"
            />
          </form>
          {found.hasNextPage && (
            <Button
              size="sm"
              onClick={() => void found.fetchNextPage()}
              disabled={found.isFetchingNextPage}
            >
              {t("partsB.orgSwitcher.more")}
            </Button>
          )}
        </>
      )}
    </div>
  );
}

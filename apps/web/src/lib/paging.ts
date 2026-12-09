// SPDX-License-Identifier: Apache-2.0
import { useEffect } from "react";
import type { PageMeta } from "@tranibor/contracts/api";

/** `getNextPageParam` of a keyset-paged list (ADR 0206): the cursor of the next page, or none. */
export function nextCursor(last: { meta: PageMeta }): string | undefined {
  return last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined;
}

/**
 * Reads every page of a keyset-paged list, one after the other (ADR 0265 §6): a list page's table searches,
 * sorts and pages the rows it holds, so it holds them all.
 */
export function useEveryPage(query: {
  hasNextPage: boolean;
  isFetchingNextPage: boolean;
  fetchNextPage: () => Promise<unknown>;
}): void {
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = query;
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);
}

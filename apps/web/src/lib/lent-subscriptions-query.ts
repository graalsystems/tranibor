// SPDX-License-Identifier: Apache-2.0
/**
 * The one read behind My AI accounts, on My account, and behind its entry in the page's index (ADR 0303).
 * `GET /me/lent-subscriptions?org=` answers 404 on a deployment that does not let a person lend a subscription
 * (`TRANIBOR_LENT_SUBSCRIPTIONS` off, the default) unless the person still has one sealed there (`open` is then
 * false), and a list otherwise: that answer is all the console knows of the setting, so the card and the index
 * share one query per organisation.
 */
import { useQueries } from "@tanstack/react-query";
import { api, ApiError } from "./api";
import type { MyLentSubscription, MyLentSubscriptionList } from "./types";

export const lentSubscriptionsKey = (org: string) =>
  ["my-lent-subscriptions", org] as const;

/** The deployment does not serve it: the route itself is absent. */
export function lentSubscriptionsNotServed(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/** Between two reads while an account is being checked (ADR 0306): it takes some seconds to a minute. */
const CHECK_EVERY_MS = 3_000;

const checking = (list: MyLentSubscriptionList | undefined) =>
  Array.isArray(list?.items) && list.items.some((item) => item.check?.state === "running");

/** What one of my organisations answered: each provider, and whether I lent mine there. */
export interface LentInOrganisation {
  org: string;
  /** Whether one can be lent here now; false: what is listed can only be withdrawn. */
  open: boolean;
  items: MyLentSubscription[];
  /** The projects my organisation's administrator lets a personal account serve; null: none. */
  inProjects: NonNullable<MyLentSubscriptionList["in_projects"]> | null;
  /** The projects I may choose, each with why its masking keeps my account out. */
  projects: NonNullable<MyLentSubscriptionList["projects"]>;
}

/**
 * The organisations whose route answered a list, in the order given; none while it is unknown, on a 404, on
 * any other error and on an answer that is no list (the demo mode's, which serves no such route). A 404 is
 * an answer, not an outage: it is never asked again on its own. Anything else is tried once more, as every
 * other read of the console is. A list is kept until a gesture here changes it, and read again every few seconds
 * while an account of it is being checked; a 404 after a list (the last
 * one withdrawn where lending is off) takes the list away.
 */
export function useMyLentSubscriptions(
  organisations: readonly string[],
): LentInOrganisation[] {
  return useQueries({
    queries: organisations.map((org) => ({
      queryKey: lentSubscriptionsKey(org),
      queryFn: () => api.myLentSubscriptions(org),
      retry: (failures: number, error: unknown) =>
        !lentSubscriptionsNotServed(error) && failures < 1,
      staleTime: Infinity,
      refetchInterval: ({ state }: { state: { data?: MyLentSubscriptionList } }) =>
        checking(state.data) && CHECK_EVERY_MS,
      refetchOnWindowFocus: false,
    })),
    combine: (results) =>
      results.flatMap((result, at) =>
        Array.isArray(result.data?.items) &&
        !lentSubscriptionsNotServed(result.error)
          ? [
              {
                org: organisations[at]!,
                open: result.data.open,
                items: result.data.items,
                inProjects: result.data.in_projects ?? null,
                projects: result.data.projects ?? [],
              },
            ]
          : [],
      ),
  });
}

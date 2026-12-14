// SPDX-License-Identifier: Apache-2.0
/**
 * The one read behind My runner and behind the link to it (S89-54, S89-90). `GET /me/runners` answers 404 on
 * a deployment that does not serve personal runners (`TRANIBOR_PERSONAL_RUNNERS` off) and the list otherwise:
 * that answer is all the console knows of the setting, so the page and the link share one query and one key.
 */
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "./api";

/** The deployment does not serve personal runners: the route itself is absent. */
export function personalRunnersNotServed(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/**
 * A 404 is an answer, not an outage: it is never asked again on its own (a page opened again, or a menu
 * opened again, asks once more). Anything else is tried once more, as every other read of the console is.
 */
export const myRunnersQuery = {
  queryKey: ["my-runners"] as const,
  queryFn: () => api.myRunners(),
  retry: (failures: number, error: unknown) => !personalRunnersNotServed(error) && failures < 1,
};

/**
 * Whether this deployment serves personal runners, known only once the route has answered: true on a list,
 * false while it is unknown, on a 404 and on any other error. Nothing is read until `asked`, so a menu that
 * stays closed asks nothing; a list once read is kept for the session, since the setting does not change
 * under a person.
 */
export function usePersonalRunnersServed(asked: boolean): boolean {
  const runners = useQuery({ ...myRunnersQuery, enabled: asked, staleTime: Infinity });
  return runners.isSuccess;
}

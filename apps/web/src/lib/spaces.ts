// SPDX-License-Identifier: Apache-2.0
/**
 * A member's space as the console tells it apart (ADR 0348 §1 and §5): My space is a place of its own, at `/space`,
 * never a project. The API names a space by a reserved slug no team project may take (`services/spaces.py`,
 * `PERSONAL_PREFIX`); a work item, a run and an action of a space keep their address under it, because a notice, the
 * waiting list and the space's runs link there and the API serves those routes for a space. Every other page under it
 * is the project frame, which a space does not have: it leads to My space.
 */
import type { SpaceAutomation } from "./types";

/** The reserved prefix of a space's slug (the API's `spaces.PERSONAL_PREFIX`). */
export const SPACE_SLUG_PREFIX = "personal-";

/** My space's own section of the console. */
export const SPACE_PATH = "/space";

export function isSpaceSlug(slug: string | null | undefined): boolean {
  return !!slug && decodeURIComponent(slug).startsWith(SPACE_SLUG_PREFIX);
}

/** The pages of a space the API serves and the console keeps under its slug: one work item, one run, one action. */
const SERVED_BELOW_A_SPACE = /^\/(items|runs|actions)\/(?!new(?:\/|$))[^/]+(?:\/.*)?$/;

/**
 * Where a path under `/p/<slug>` must go instead: My space for a space's project frame (its overview, board,
 * settings…), nothing for a team project or for a page of a space the API serves.
 */
export function spaceRedirect(slug: string, pathname: string): string | null {
  if (!isSpaceSlug(slug)) return null;
  const base = /^\/p\/[^/]+/.exec(pathname)?.[0] ?? "";
  const below = pathname.slice(base.length);
  return SERVED_BELOW_A_SPACE.test(below) ? null : SPACE_PATH;
}

/** The tabs of My space (ADR 0348, "What the person sees"), in their order; the overview is `/space` itself. */
export const SPACE_TABS = [
  "overview",
  "discussions",
  "automations",
  "runs",
  "artifacts",
  "files",
  "memory",
  "connections",
  "spend",
] as const;
export type SpaceTab = (typeof SPACE_TABS)[number];

export function spaceTabPath(tab: SpaceTab): string {
  return tab === "overview" ? SPACE_PATH : `${SPACE_PATH}/${tab}`;
}

/** The gestures a row of what runs in one's name offers: a stopped one can only be deleted (the API's 409). */
export function automationGestures(row: Pick<SpaceAutomation, "state">): {
  pause: boolean;
  resume: boolean;
  remove: boolean;
} {
  return {
    pause: row.state === "active" || row.state === "failing",
    resume: row.state === "paused",
    remove: true,
  };
}

/** A month's spend against its cap, as a share from 0 to 1; null without a cap. */
export function capShare(spent: number, cap: number | null | undefined): number | null {
  if (cap === null || cap === undefined || cap <= 0) return null;
  return Math.min(Math.max(spent / cap, 0), 1);
}

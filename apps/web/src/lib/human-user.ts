// SPDX-License-Identifier: Apache-2.0
import type { Translate } from "@/lib/next-step";
import type { Responsible } from "@/lib/types";

/**
 * The one template a human step's `user` may hold beside an e-mail address (ADR 0247 §9): the work item's
 * responsible person, resolved by the API when a request is listed or answered. Spelled as the contract
 * spells it (`RESPONSIBLE_TEMPLATE`, packages/contracts).
 */
export const RESPONSIBLE_TEMPLATE = "{{ work_item.responsible }}";

/**
 * The name the template stands for on one work item: its responsible person's display name, else their
 * address, as the API resolves it, so only once they have accepted and may still hold it (ADR 0247 §3, §9).
 * Null otherwise: nobody holds it yet, or the person is not visible to the reader.
 */
export function responsibleName(holder: Responsible | null | undefined): string | null {
  if (!holder || holder.state !== "accepted" || holder.can_hold === false) return null;
  return holder.display_name || holder.email || null;
}

/**
 * How a page names a human step's `user`: the person's address, or for the template the work item's
 * responsible by name when one is known (`holder`), else the words for the role; never the braces.
 */
export function humanUserLabel(
  user: string,
  t: Translate,
  holder: string | null = null,
): string {
  return user.trim() === RESPONSIBLE_TEMPLATE
    ? (holder ?? t("workflow.actor.responsible"))
    : user;
}

/** The one placeholder a group may hold (S59-01): `{project}-maintainers` is the work item's project's maintainers. */
export const PROJECT_PLACEHOLDER = "{project}";

/**
 * The group a person must carry, as the API resolves it for a project (`group_for`, packages/core): the
 * placeholder replaced by the project's slug; without a project, the group as written.
 */
export function groupFor(group: string, project: string | null): string {
  const name = group.trim();
  return project ? name.replaceAll(PROJECT_PLACEHOLDER, project) : name;
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMessages } from "@/lib/i18n";
import { isSpaceSlug } from "@/lib/spaces";

/**
 * Where a work item, a run or an action is: a team project's slug as written, or "My space" for a member's space,
 * whose reserved slug names nothing a person reads (ADR 0348 §1: a space is never shown as a project).
 */
export function PlaceName({ slug }: { slug: string | null | undefined }) {
  const { t } = useMessages();
  if (!slug) return <span>—</span>;
  if (isSpaceSlug(slug)) return <span data-testid="place-my-space">{t("shell.space.title")}</span>;
  return <span data-verbatim>{slug}</span>;
}

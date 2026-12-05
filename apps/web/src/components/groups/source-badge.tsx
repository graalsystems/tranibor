// SPDX-License-Identifier: Apache-2.0
"use client";

import { Badge } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { MemberGroup } from "@/lib/types";

/** Where a group comes from: written here, pushed by the identity provider (ADR 0160), or its sign-in claim. */
export type GroupSource = MemberGroup["source"];

export const SOURCE_LABELS: Record<GroupSource, MessageKey> = {
  internal: "admin.groupSource.internal",
  scim: "admin.groupSource.scim",
  identity_provider: "admin.groupSource.identityProvider",
};

export function SourceBadge({ source }: { source: GroupSource }) {
  const { t } = useMessages();
  return (
    <Badge
      tone={source === "internal" ? "neutral" : "info"}
      variant="plain"
      data-testid="group-source"
    >
      {t(SOURCE_LABELS[source])}
    </Badge>
  );
}

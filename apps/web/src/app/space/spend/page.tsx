// SPDX-License-Identifier: Apache-2.0
"use client";

import { SpaceSpend } from "@/components/space/spend";
import { useSession } from "@/lib/session";

/** What the person's space spent this month, by day, by what runs in their name, or by assistant. */
export default function SpaceSpendPage() {
  const { org } = useSession();
  return <SpaceSpend org={org} />;
}

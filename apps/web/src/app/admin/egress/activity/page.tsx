// SPDX-License-Identifier: Apache-2.0
"use client";

import { NetworkActivityCard } from "@/components/admin/network-activity";
import { NetworkTabs } from "@/components/egress/network-tabs";
import { useSession } from "@/lib/session";

/** What the organisation's runs reached or were refused (ADR 0070), refusals first. */
export default function NetworkActivityPage() {
  const { org } = useSession();
  return (
    <div className="space-y-6">
      <NetworkTabs active="activity" />
      <NetworkActivityCard org={org} />
    </div>
  );
}

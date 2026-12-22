// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { NetworkCeilingCard } from "@/components/admin/network-ceiling";
import { OutboundProxyCard } from "@/components/admin/outbound-proxy";
import { richMessage } from "@/components/admin/rich-message";
import { NetworkTabs, useOrgAdmin } from "@/components/egress/network-tabs";
import { GATEWAY_HREF } from "@/lib/egress";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * What is set once: the bounds of what agents may reach (ADR 0070) and the outbound proxy (ADR 0087).
 * Each is one line that says what is set, and opens on its form. The MCP gateway is with the MCP
 * servers it fronts.
 */
export default function NetworkSettingsPage() {
  const { org } = useSession();
  const { t } = useMessages();
  const admin = useOrgAdmin();
  return (
    <div className="space-y-6">
      <NetworkTabs active="settings" />
      <div className="space-y-3">
        <NetworkCeilingCard org={org} canEdit={admin} />
        <OutboundProxyCard org={org} canEdit={admin} />
      </div>
      {admin && (
        <p className="text-sm text-ink-muted">
          {richMessage(t("admin.egress.gatewayElsewhere"), {
            link: (
              <Link href={GATEWAY_HREF} className="underline">
                {t("admin.egress.gatewayLink")}
              </Link>
            ),
          })}
        </p>
      )}
    </div>
  );
}

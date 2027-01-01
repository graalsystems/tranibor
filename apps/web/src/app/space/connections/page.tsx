// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { ConnectedAccounts } from "@/components/assistants/connected-accounts";
import { Card } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * What the person lent their space: their connected accounts (ADR 0135), and the ways to their runner and their AI
 * account, which keep their own pages.
 */
export default function SpaceConnectionsPage() {
  const { t } = useMessages();
  const { org } = useSession();
  return (
    <div className="space-y-6">
      <ConnectedAccounts org={org} />
      <Card title={t("shell.space.connectionsMore")}>
        <ul className="space-y-2 text-sm">
          <li>
            <Link href="/me/connected-accounts">{t("shell.connectedAccounts.title")}</Link>
          </li>
          <li>
            <Link href="/me/runners">{t("shell.myRunners.title")}</Link>
          </li>
          <li>
            <Link href="/account#lent-subscription">{t("shell.space.connectionsAiAccount")}</Link>
          </li>
          <li>
            <Link href="/me/apps">{t("myApps.title")}</Link>
          </li>
          <li>
            <Link href="/me/event-rules">{t("shell.eventRules.title")}</Link>
          </li>
        </ul>
      </Card>
    </div>
  );
}

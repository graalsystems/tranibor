// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRouter, useSearchParams } from "next/navigation";
import {
  ConnectedAccounts,
  ReturnAfterConnection,
} from "@/components/assistants/connected-accounts";
import { MySources } from "@/components/assistants/my-sources";
import { OrgPageHeader } from "@/components/org-page-header";
import { useMessages } from "@/lib/i18n";

/** My connected accounts; the consent callback lands here with `?connected=` (S63-18). */
export default function ConnectedAccountsPage() {
  const router = useRouter();
  const { t } = useMessages();
  const connected = useSearchParams().get("connected");
  return (
    <div className="space-y-6">
      {connected && (
        <ReturnAfterConnection onReturn={(path) => router.replace(path)} />
      )}
      <OrgPageHeader
        title={t("shell.connectedAccounts.title")}
        eyebrow={t("shell.nav.assistants")}
      />
      <MySources />
      <ConnectedAccounts />
    </div>
  );
}

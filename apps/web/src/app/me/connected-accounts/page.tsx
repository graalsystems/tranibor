// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { ConnectedAccounts, ReturnAfterConnection } from "@/components/assistants/connected-accounts";
import { OrgPageHeader } from "@/components/org-page-header";

/** My connected accounts; the consent callback lands here with `?connected=` (S63-18). */
export default function ConnectedAccountsPage() {
  const router = useRouter();
  const connected = useSearchParams().get("connected");
  return (
    <div className="space-y-6">
      {connected && <ReturnAfterConnection onReturn={(path) => router.replace(path)} />}
      <OrgPageHeader title="Connected accounts" eyebrow="Assistants" />
      <ConnectedAccounts />
    </div>
  );
}

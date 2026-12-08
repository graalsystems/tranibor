// SPDX-License-Identifier: Apache-2.0
"use client";

import { NewRemoteCredential } from "@/components/remote/credentials";
import { Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** Add a credential for remote agents: the creation page of the credentials' list (ADR 0265 §4). */
export default function NewRemoteCredentialPage() {
  const { org } = useSession();
  const { t } = useMessages();
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  return <NewRemoteCredential org={org} />;
}

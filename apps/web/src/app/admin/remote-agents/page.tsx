// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import { RemoteCredentials } from "@/components/remote/credentials";
import { buttonClasses, Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** The credentials remote agents are reached with (ADR 0062), and the way to register an agent. */
function RemoteAgentsAdmin() {
  const { org } = useSession();
  const { t } = useMessages();
  const connected = useSearchParams().get("connected");
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("admin.remoteAgents.intro")}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Link href="/agents/new/remote" className={buttonClasses("primary")}>
          {t("admin.remoteAgents.register")}
        </Link>
        <ProcedurePanel target="agent:remote.a2a" autoOpen={false} />
        <ProcedurePanel
          target="agent:remote.a2a"
          cardHost="a2a.atlassian.com"
          label={t("admin.remoteAgents.setUpRovo")}
          autoOpen={false}
        />
      </div>
      <RemoteCredentials org={org} connected={connected} />
    </div>
  );
}

export default function RemoteAgentsAdminPage() {
  const { t } = useMessages();
  return (
    <Suspense fallback={<Empty>{t("admin.common.loading")}</Empty>}>
      <RemoteAgentsAdmin />
    </Suspense>
  );
}

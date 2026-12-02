// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRouter } from "next/navigation";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import { RemoteAgentForm } from "@/components/remote/remote-agent-form";
import { Breadcrumbs, Empty } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { useMessages } from "@/lib/i18n";
import { hostOf } from "@/lib/procedures";
import { useSession } from "@/lib/session";

/** A remote agent (A2A), registered from its card (ADR 0062, S39-08). */
export default function NewRemoteAgentPage() {
  const { t } = useMessages();
  const router = useRouter();
  const { org } = useSession();
  return (
    <div className="space-y-6">
      <Breadcrumbs
        steps={[
          { href: "/agents", label: t("agents.page.title") },
          { href: "/agents/new", label: t("agents.newAgent.title") },
          { label: t("agents.newRemote.crumb") },
        ]}
      />
      <OrgPageHeader
        title={t("agents.newRemote.title")}
        description={t("agents.newRemote.description")}
      />
      {org ? (
        <RemoteAgentForm
          org={org}
          onDone={(agent) => router.push(`/agents/${agent.slug}`)}
          // The generic A2A procedure; the Rovo one as soon as the card address is Atlassian's.
          procedure={(cardUrl) => (
            <ProcedurePanel
              target="agent:remote.a2a"
              cardHost={hostOf(cardUrl)}
            />
          )}
        />
      ) : (
        <Empty>{t("agents.common.readingSession")}</Empty>
      )}
    </div>
  );
}

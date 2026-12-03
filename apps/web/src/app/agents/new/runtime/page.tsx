// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRouter, useSearchParams } from "next/navigation";
import {
  RUNTIME_LABEL,
  RuntimeAgentForm,
  type RuntimeKind,
} from "@/components/agents/runtime-agent-form";
import { Breadcrumbs, Empty } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";

const LEAD: Record<RuntimeKind, MessageKey> = {
  prompt: "agents.newRuntime.lead.prompt",
  voice: "agents.newRuntime.lead.voice",
  hosted: "agents.newRuntime.lead.hosted",
};

function kindOf(value: string | null): RuntimeKind {
  return value === "voice" || value === "hosted" ? value : "prompt";
}

/** A prompt, voice or hosted agent (ADR 0080, S41-12). */
export default function NewRuntimeAgentPage() {
  const { t } = useMessages();
  const router = useRouter();
  const { org } = useSession();
  const kind = kindOf(useSearchParams().get("kind"));
  return (
    <div className="space-y-6">
      <Breadcrumbs
        steps={[
          { href: "/agents", label: t("agents.page.title") },
          { href: "/agents/new", label: t("agents.newAgent.title") },
          { label: t(RUNTIME_LABEL[kind]) },
        ]}
      />
      <OrgPageHeader
        title={t(RUNTIME_LABEL[kind])}
        description={t(LEAD[kind])}
      />
      {org ? (
        <RuntimeAgentForm
          key={kind}
          org={org}
          kind={kind}
          onDone={(agent) => router.push(`/agents/${agent.slug}`)}
        />
      ) : (
        <Empty>{t("agents.common.readingSession")}</Empty>
      )}
    </div>
  );
}

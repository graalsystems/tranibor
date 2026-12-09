// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use } from "react";
import {
  PinAgentForm,
  pinnableAgents,
} from "@/components/agents/pin-agent-form";
import { Card, Empty, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * Pin an agent (rule A, ADR 0265 §4): the creation page of the project's pins. Once pinned, the
 * project's agents open again.
 */
export default function PinProjectAgentPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { org } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const back = `/p/${encodeURIComponent(slug)}/agents`;
  const registry = useQuery({
    queryKey: ["agents", org],
    queryFn: () => api.agents(org),
  });
  const agents = pinnableAgents(registry.data ?? [], slug);
  return (
    <Card title={t("project.agents.pinTitle")}>
      <div className="space-y-4">
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("project.agents.nothingPinnedText")}
        </p>
        {!registry.data ? (
          <ReadState lecture={registry} quoi={t("project.agents.registry")} />
        ) : agents.length === 0 ? (
          <Empty>{t("project.agents.nothingToPin")}</Empty>
        ) : (
          <PinAgentForm
            projet={slug}
            agents={agents}
            onPinned={() => router.push(back)}
          />
        )}
        <p className="text-sm">
          <Link href={back}>{t("project.agents.back")}</Link>
        </p>
      </div>
    </Card>
  );
}

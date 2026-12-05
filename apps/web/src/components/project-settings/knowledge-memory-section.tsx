// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { SettingsSection } from "@/components/project-settings/section";
import { ProjectMemoryStore } from "@/components/memory-store";
import { Card } from "@/components/ui";
import { api } from "@/lib/api";
import { servedToProject } from "@/lib/knowledge";
import { useSession } from "@/lib/session";
import { useMessages } from "@/lib/i18n";

/** Whether the project's memory is on, read from its policy (`memory.enabled`, on by default). */
export function memoryIsOn(policyJson: unknown): boolean {
  const memory = (
    policyJson as { memory?: { enabled?: boolean } } | null | undefined
  )?.memory;
  return memory?.enabled !== false;
}

/** What the project's runs read and remember. Both have their own pages: this section counts and points. */
export function KnowledgeMemorySection({ slug }: { slug: string }) {
  const { org } = useSession();
  const { t } = useMessages();
  const bases = useQuery({
    queryKey: ["knowledge", org],
    queryFn: () => api.knowledgeBases(org),
  });
  const policy = useQuery({
    queryKey: ["policy", slug],
    queryFn: () => api.policy(slug),
  });
  const served = (bases.data ?? []).filter((b) => servedToProject(b, slug));
  return (
    <SettingsSection
      id="knowledge-memory"
      title={t("project.knowledgeMemory.title")}
      lead={t("project.knowledgeMemory.lead")}
    >
      <div className="grid gap-4 md:grid-cols-2">
        <Card title={t("project.knowledgeMemory.knowledge")}>
          <p className="text-sm" data-testid="knowledge-count">
            {bases.data
              ? t(
                  served.length === 1
                    ? "project.knowledgeMemory.basesOne"
                    : "project.knowledgeMemory.basesMany",
                  {
                    count: served.length,
                  },
                )
              : t("project.knowledgeMemory.reading")}
          </p>
          <p className="mt-2 text-xs">
            <Link href={`/p/${slug}/knowledge`}>
              {t("project.knowledgeMemory.openKnowledge")}
            </Link>
          </p>
        </Card>
        <Card title={t("project.knowledgeMemory.memory")}>
          <p className="text-sm" data-testid="memory-state">
            {policy.data
              ? memoryIsOn(policy.data.json)
                ? t("project.knowledgeMemory.memoryOn")
                : t("project.knowledgeMemory.memoryOff")
              : t("project.knowledgeMemory.reading")}
          </p>
          <ProjectMemoryStore slug={slug} />
          <p className="mt-2 text-xs">
            <Link href={`/p/${slug}/memory`}>
              {t("project.knowledgeMemory.openMemory")}
            </Link>
            <span className="text-ink-muted">
              {t("project.knowledgeMemory.switched")}
            </span>
          </p>
        </Card>
      </div>
    </SettingsSection>
  );
}

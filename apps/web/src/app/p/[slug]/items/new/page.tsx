// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use } from "react";
import { NewWorkItemForm } from "@/components/workflows/new-work-item";
import { Card, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { trackerOf } from "@/lib/tracker";

/**
 * A new work item (rule A, ADR 0265 §4): the creation page of the project's work items list, with the
 * board's form — the workflow (the default first), a title, a description, a size, a budget. With an
 * external tracker the platform files the issue there first (ADR 0059). Once filed, its page opens.
 */
export default function NewWorkItemPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const base = `/p/${encodeURIComponent(slug)}`;
  const workflows = useQuery({
    queryKey: ["workflows", slug],
    queryFn: () => api.workflows(slug),
  });
  const connectors = useQuery({
    queryKey: ["connectors", slug],
    queryFn: () => api.connectors(slug),
  });
  const ordered = [...(workflows.data ?? [])].sort(
    (a, b) => Number(b.is_default) - Number(a.is_default),
  );
  return (
    <Card title={t("board.newWorkItem")}>
      <div className="max-w-2xl space-y-4">
        {!workflows.data ? (
          <ReadState
            lecture={workflows}
            quoi={t("project.workflows.readWorkflows")}
          />
        ) : (
          <NewWorkItemForm
            slug={slug}
            workflows={ordered.map((w) => w.name)}
            initial={ordered[0]?.name ?? ""}
            tracker={trackerOf(connectors.data)}
            onDone={(item) => {
              void client.invalidateQueries({ queryKey: ["items", slug] });
              router.push(`${base}/items/${encodeURIComponent(item.id)}`);
            }}
          />
        )}
        <p className="text-sm">
          <Link href={`${base}/items`}>{t("project.items.back")}</Link>
        </p>
      </div>
    </Card>
  );
}

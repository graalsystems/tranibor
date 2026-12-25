// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Brain } from "lucide-react";
import Link from "next/link";
import { useMySpace } from "@/components/space/my-space";
import { Card, Empty, ReadState } from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * What the person's assistants remember of them (ADR 0136): one memory per assistant installation, read and erased
 * in its workspace's Memory tab. Off when the organisation's space policy turns memory off.
 */
export default function SpaceMemoryPage() {
  const { t } = useMessages();
  const { org } = useSession();
  const policy = useMySpace(org).data?.policy;
  const assistants = useQuery({ queryKey: ["my-assistants"], queryFn: () => assistantsApi.myAssistants() });
  const mine = (assistants.data?.items ?? []).filter((each) => each.org === org);
  return (
    <div className="space-y-4">
      {policy && !policy.memory_enabled && (
        <p className="text-sm text-ink-muted" data-testid="space-memory-off">
          {t("shell.space.memoryOff")}
        </p>
      )}
      {!assistants.data ? (
        <ReadState lecture={assistants} quoi={t("shell.space.memoryReading")} />
      ) : mine.length === 0 ? (
        <Empty icon={Brain} hue={2}>
          {t("shell.space.memoryNone")}
        </Empty>
      ) : (
        <Card title={t("shell.space.memoryTitle")}>
          <ul className="divide-y divide-line">
            {mine.map((each) => (
              <li key={each.slug} className="flex flex-wrap items-baseline justify-between gap-3 py-2 text-sm">
                <span data-verbatim>{each.display_name ?? each.name}</span>
                <Link href={`/assistants/${encodeURIComponent(each.org)}/${encodeURIComponent(each.slug)}?tab=Memory`}>
                  {t("shell.space.memoryOpen")}
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { startConnection } from "@/components/assistants/connected-accounts";
import {
  giveTheToken,
  sourceActionKey,
  useConversationSources,
} from "@/components/ask/sources-chip";
import { DataTable, type DataColumn } from "@/components/data-table";
import { SourceName } from "@/components/source-name";
import { Badge, Button, Card, ErrorNote } from "@/components/ui";
import type { ConversationSource } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * "Sources Ask can use" (S63-119, ADR 0277): the MCP servers an administrator opened to Ask, each with the state of
 * the person's own access and the one gesture that fixes it (Connect, Sign in again, Reconnect), through the
 * same connection flow as the accounts below. Hidden when nothing is open or the read failed.
 */
export function MySources() {
  const { t } = useMessages();
  const { org } = useSession();
  const sources = useConversationSources({ org });
  const [error, setError] = useState<string | null>(null);
  const items = sources.data?.items ?? [];
  if (sources.isError || items.length === 0) return null;

  async function connect(source: ConversationSource) {
    setError(null);
    if (giveTheToken(source)) return;
    try {
      await startConnection(source.connector, org as string);
    } catch (cause) {
      setError(
        t("ask.sourcesFailed", {
          reason: cause instanceof Error ? cause.message : source.connector,
        }),
      );
    }
  }

  const columns: DataColumn<ConversationSource>[] = [
    {
      key: "source",
      header: t("ask.sourcesColSource"),
      cell: (s) => <SourceName title={s.title} url={s.website_url} />,
      sortValue: (s) => s.title,
    },
    {
      key: "reads",
      header: t("ask.sourcesColReads"),
      className: "text-xs",
      cell: (s) => t(`ask.sourcesIdentity.${s.identity}`),
      sortValue: (s) => s.identity,
    },
    {
      key: "state",
      header: t("ask.sourcesColState"),
      cell: (s) => (
        <Badge tone={s.state === "ready" ? "ok" : "warn"}>
          {t(`ask.sourcesState.${s.state}`)}
        </Badge>
      ),
      sortValue: (s) => s.state,
    },
    {
      key: "tools",
      header: t("ask.sourcesColTools"),
      className: "text-xs",
      cell: (s) => t("ask.sourcesTools", { n: s.tools }),
      sortValue: (s) => s.tools,
    },
    {
      key: "action",
      header: t("ask.sourcesColAction"),
      cell: (s) =>
        s.state === "ready" ? null : (
          <Button
            size="sm"
            aria-label={t("ask.sourcesActionFor", {
              action: t(`ask.sourcesAction.${sourceActionKey(s)}`),
              name: s.title,
            })}
            onClick={() => void connect(s)}
          >
            {t(`ask.sourcesAction.${sourceActionKey(s)}`)}
          </Button>
        ),
    },
  ];

  return (
    <Card title={t("ask.sourcesTitle")}>
      <div className="space-y-3" data-testid="my-sources">
        <p className="text-sm text-ink-muted">{t("ask.sourcesIntro")}</p>
        {error && <ErrorNote>{error}</ErrorNote>}
        <DataTable
          rows={items}
          columns={columns}
          rowKey={(s) => s.connector}
          testId="my-sources-table"
          rowTestId={(s) => `my-source-${s.connector}`}
          empty={t("ask.sourcesEmpty")}
        />
      </div>
    </Card>
  );
}

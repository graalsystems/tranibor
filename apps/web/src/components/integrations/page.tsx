// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { AiClientCatalogue } from "@/components/agents/catalogue";
import { McpClients } from "@/components/agents/mcp-clients";
import { Glossary } from "@/components/glossary";
import { Button, Empty } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { A2A_ENTRY, estClient } from "@/lib/integrations";
import { useSession } from "@/lib/session";
import { useTokens } from "@/lib/use-tokens";
import { A2aIntegration } from "./a2a";
import { ClientTabs, IntegrationsPanel } from "./panel";

/**
 * The Integrations page, at the scale of the organisation or of a project (ADR 0030).
 *
 * "How do I connect to Tranibor from my Claude?" The product owner's question on
 * 2026-10-05. The answer fits on this page: a tab per client, a token minted for it,
 * the snippet to paste, and the finding that it connected. At the organisation's scale it is "Connect my
 * assistant", opened from the menu under the person's name (S91-39); a project keeps its Integrations entry.
 */
export function IntegrationsPage({
  client,
  projet,
}: {
  client: string;
  projet?: string;
}) {
  const { t } = useMessages();
  const base = projet ? `/p/${projet}/integrations` : "/integrations";
  const { org } = useSession();
  return (
    <div className="space-y-6">
      {!projet && (
        <div className="space-y-2">
          <OrgPageHeader
            title={t("shell.nav.connectAssistant")}
            description={t("assistants.integrations.description")}
          />
          <Glossary ici="clients" />
        </div>
      )}
      {client === A2A_ENTRY.id ? (
        // An application or another agent (S62-11): a page of steps, not an MCP client's snippet.
        <div className="space-y-6">
          <ClientTabs client={client} base={base} />
          <A2aIntegration org={org} projet={projet} />
        </div>
      ) : estClient(client) ? (
        <IntegrationsPanel client={client} projet={projet} base={base} />
      ) : (
        <Empty title={t("assistants.integrations.unknownTitle")}>
          {t("assistants.integrations.unknown", { client })}
        </Empty>
      )}
      {!projet && client !== A2A_ENTRY.id && <OrganisationClients />}
    </div>
  );
}

/**
 * Everything about AI clients lives on the Integrations page (S30-04, plan item 7): the caller's clients — and the
 * external agent each acts as — and the assistants that connect in one click. The agents' page is
 * the registry only.
 */
function OrganisationClients() {
  const { t } = useMessages();
  const { org } = useSession();
  const agents = useQuery({
    queryKey: ["agents", org],
    queryFn: () => api.agents(org),
  });
  const tokens = useTokens({ kind: "mcp" });
  return (
    <>
      <McpClients org={org} clients={tokens.rows} agents={agents.data ?? []} />
      {tokens.hasNextPage && (
        <Button
          size="sm"
          onClick={() => void tokens.fetchNextPage()}
          disabled={tokens.isFetchingNextPage}
        >
          {t("assistants.integrations.moreClients")}
        </Button>
      )}
      <AiClientCatalogue org={org} />
    </>
  );
}

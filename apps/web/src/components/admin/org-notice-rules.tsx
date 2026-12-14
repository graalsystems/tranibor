// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { NoticeHistory } from "@/components/notices/notice-history";
import { NoticeRoutingEditor } from "@/components/notices/notice-routing";
import { Heading, Lead, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";

/** Where the organisation's own events go: an agent's budget, the memory's report (ADR 0294 §4). */
export function OrgNoticeRulesAdmin({ org }: { org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const key = ["org-notice-rules", org];
  const view = useQuery({ queryKey: key, queryFn: () => api.orgNoticeRules(org), retry: false });
  const notices = useQuery({ queryKey: ["org-notices", org], queryFn: () => api.orgNotices(org), retry: false });
  return (
    <section className="space-y-4" aria-labelledby="org-notices" data-testid="org-notice-rules">
      <div className="space-y-1">
        <Heading as="h2" size="md" id="org-notices">
          {t("admin.notices.orgTitle")}
        </Heading>
        <Lead>{t("admin.notices.orgLead")}</Lead>
      </div>
      <ReadState lecture={view} quoi={t("admin.notices.read")} />
      {view.data && (
        <>
          <NoticeRoutingEditor
            initial={view.data}
            events={view.data.events}
            connectors={view.data.connectors}
            noConnector={t("admin.notices.orgNoConnector")}
            onSave={async (routing) => {
              client.setQueryData(key, await api.putOrgNoticeRules(org, routing));
            }}
            onTest={(destination) => api.testOrgNoticeDestination(org, destination)}
          />
          <NoticeHistory notices={notices} events={view.data.events} />
        </>
      )}
    </section>
  );
}

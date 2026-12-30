// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Alert, Card } from "@/components/ui";
import { api } from "@/lib/api";
import { dayAndTime } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Agent, AgentRead } from "@/lib/types";

/**
 * Who read a personal agent, for its owner (ADR 0348 §13, S105-21). An administrator reads someone's personal
 * agent for audit, and whoever decides its promotion reads it while it waits; every such read is in the audit
 * log, and its owner reads them here: who, when, what. The card shows only to the agent's owner; the server
 * refuses anyone else.
 */

const WHAT: Record<string, MessageKey> = {
  definition: "agents.reads.what.definition",
  version: "agents.reads.what.version",
  source_file: "agents.reads.what.sourceFile",
  access: "agents.reads.what.access",
  export: "agents.reads.what.export",
  evaluations: "agents.reads.what.evaluations",
  capability_requests: "agents.reads.what.capabilityRequests",
  feedback_candidates: "agents.reads.what.feedbackCandidates",
  permission_trial: "agents.reads.what.permissionTrial",
};

function useWhat() {
  const { t } = useMessages();
  return (read: AgentRead) => {
    const key = WHAT[read.read];
    const what = key ? t(key) : read.read;
    const where = [
      read.version != null ? `v${read.version}` : null,
      read.path ?? null,
    ]
      .filter(Boolean)
      .join(" · ");
    return where ? `${what} (${where})` : what;
  };
}

export function AgentReads({ org, agent }: { org: string; agent: Agent }) {
  const { t } = useMessages();
  const { me } = useSession();
  const what = useWhat();
  const mine =
    agent.scope === "personal" &&
    Boolean(me?.email) &&
    agent.owner === me?.email;
  const reads = useQuery({
    queryKey: ["agent-reads", org, agent.slug],
    queryFn: () => api.agentReads(org, agent.slug),
    enabled: mine && Boolean(org),
  });
  if (!mine) return null;

  return (
    <Card title={t("agents.reads.title")}>
      <div className="space-y-3 text-sm" data-testid="agent-reads">
        <p className="text-xs text-ink-muted">{t("agents.reads.intro")}</p>
        {reads.error ? (
          <Alert tone="danger">
            {reads.error instanceof Error
              ? reads.error.message
              : t("agents.reads.failed")}
          </Alert>
        ) : reads.data && reads.data.items.length === 0 ? (
          <p className="text-ink-muted">{t("agents.reads.none")}</p>
        ) : (
          <ul className="divide-y divide-line">
            {(reads.data?.items ?? []).map((read, index) => (
              <li
                key={`${read.at}-${index}`}
                className="flex flex-wrap items-baseline justify-between gap-2 py-1.5"
              >
                <span>
                  <span className="font-medium">
                    {read.reader ?? t("agents.reads.goneReader")}
                  </span>{" "}
                  <span className="text-ink-muted">{what(read)}</span>
                </span>
                <time dateTime={read.at} className="text-xs text-ink-muted">
                  {dayAndTime(read.at)}
                </time>
              </li>
            ))}
          </ul>
        )}
        {reads.data?.more && (
          <p className="text-xs text-ink-muted">{t("agents.reads.more")}</p>
        )}
      </div>
    </Card>
  );
}

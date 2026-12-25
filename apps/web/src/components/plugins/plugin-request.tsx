// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { RequestForm, RequestStatus } from "@/components/catalogue/mcp-requests";
import { Button, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";

/**
 * The request for a plugin that is not installed (ADR 0267, S100-12), on the plugin's own page. A member asks
 * an administrator for it and reads the answer; an administrator sees who asked and why, installs it below
 * (which answers the request) or refuses. Nothing shows when the requests cannot be read.
 */
export function PluginRequest({
  org,
  name,
  available,
}: {
  org: string;
  name: string;
  /** a source offers a version this core runs: without one, asking could not be answered */
  available: boolean;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const requests = useQuery({
    queryKey: ["mcp-requests", org],
    queryFn: () => api.mcpRequests(org, "all"),
    retry: false,
  });
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!requests.data) return null;
  // Newest first, as the API lists them: the last word on this plugin.
  const last = requests.data.items.find((r) => r.plugin === name);
  const waiting = last?.status === "requested" ? last : undefined;
  if (requests.data.can_decide) {
    if (!waiting) return null;
    const refuse = async () => {
      setError(null);
      try {
        await api.refuseMcpRequest(org, waiting.id);
        await client.invalidateQueries({ queryKey: ["mcp-requests", org] });
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : String(cause));
      }
    };
    return (
      <div className="space-y-2 text-sm" data-testid="plugin-request">
        <p>
          {t("assistants.mcp.request.askedBy", {
            who: waiting.requested_by,
            when: relative(waiting.requested_at),
          })}
          {waiting.reason && (
            <>
              {": "}
              <span data-verbatim>{waiting.reason}</span>
            </>
          )}
        </p>
        <p className="text-ink-muted">
          {t("assistants.plugins.request.adminHint")}
        </p>
        <Button size="sm" onClick={() => void refuse()}>
          {t("assistants.mcp.request.refuse")}
        </Button>
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    );
  }
  if (!available && !last) return null;
  return (
    <div className="max-w-xl space-y-3 text-sm" data-testid="plugin-request">
      {last && last.status !== "approved" && !asking && (
        <p>
          {t("assistants.plugins.request.yours")}{" "}
          <RequestStatus request={last} />
        </p>
      )}
      {asking ? (
        <RequestForm org={org} plugin={name} onDone={() => setAsking(false)} />
      ) : (
        !waiting &&
        available && (
          <Button tone="accent" onClick={() => setAsking(true)}>
            {t("assistants.plugins.request.ask")}
          </Button>
        )
      )}
    </div>
  );
}

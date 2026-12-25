// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Button, Empty, ErrorNote, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { McpCatalogueEntry, McpRequest } from "@/lib/types";

/** Open requests first, newest first within each group: what waits is what the tab counts. */
export function openFirst(requests: McpRequest[]): McpRequest[] {
  const rank = (r: McpRequest) => (r.status === "requested" ? 0 : 1);
  return [...requests].sort(
    (a, b) => rank(a) - rank(b) || b.requested_at.localeCompare(a.requested_at),
  );
}

export const openOf = (requests: McpRequest[]): McpRequest[] =>
  requests.filter((r) => r.status === "requested");

/**
 * A member asks an administrator for a server (ADR 0267): one of the library's (`entry`), or an address the
 * library does not list; or for a plugin, by its name (S100-12). Nothing is installed and no secret is typed here: the request waits in the inbox of
 * those who can install, and is answered there.
 */
export function RequestForm({
  org,
  entry,
  plugin,
  onDone,
}: {
  org: string;
  entry?: McpCatalogueEntry;
  plugin?: string;
  onDone: () => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [url, setUrl] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  async function send() {
    setError(null);
    setBusy(true);
    try {
      await api.requestMcpServer(org, {
        ...(plugin
          ? { plugin }
          : entry
            ? { entry_id: entry.id }
            : { url: url.trim() }),
        reason: reason.trim(),
      });
      await client.invalidateQueries({ queryKey: ["mcp-requests", org] });
      setSent(true);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.mcp.request.refused"),
      );
    } finally {
      setBusy(false);
    }
  }
  if (sent)
    return (
      <div className="space-y-4 text-sm" data-testid="request-sent">
        <p role="status">
          {plugin
            ? t("assistants.plugins.request.sent")
            : t("assistants.mcp.request.sent")}
        </p>
        <Button onClick={onDone}>{t("assistants.mcp.request.close")}</Button>
      </div>
    );
  return (
    <form
      className="space-y-4 text-sm"
      onSubmit={(event) => {
        event.preventDefault();
        void send();
      }}
    >
      <p className="text-ink-muted">
        {plugin
          ? t("assistants.plugins.request.intro")
          : t("assistants.mcp.request.intro")}
      </p>
      {plugin ? null : entry ? (
        <p className="text-ink-muted" data-verbatim>
          {entry.description}
        </p>
      ) : (
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">
            {t("assistants.mcp.custom.urlLabel")}
          </span>
          <Input
            className="w-full"
            type="url"
            placeholder="https://mcp.example.com/mcp"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
          />
        </label>
      )}
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("assistants.mcp.request.reason")}
        </span>
        <Input
          className="w-full"
          maxLength={500}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </label>
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex gap-2">
        <Button
          type="submit"
          tone="accent"
          disabled={
            busy || (!plugin && !entry && !url.trim().startsWith("https://"))
          }
        >
          {t("assistants.mcp.request.send")}
        </Button>
        <Button onClick={onDone}>{t("assistants.library.cancel")}</Button>
      </div>
    </form>
  );
}

/**
 * The requests tab: what was asked, by whom, and where it stands. An administrator approves (the install
 * drawer opens ready to fill, and the request closes once the server is installed) or refuses.
 */
export function RequestsList({
  org,
  requests,
  canDecide,
  onApprove,
}: {
  org: string;
  requests: McpRequest[];
  canDecide: boolean;
  onApprove: (request: McpRequest) => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  async function refuse(request: McpRequest) {
    setError(null);
    try {
      await api.refuseMcpRequest(org, request.id);
      await client.invalidateQueries({ queryKey: ["mcp-requests", org] });
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.mcp.request.refused"),
      );
    }
  }
  if (requests.length === 0)
    return <Empty title={t("assistants.mcp.request.none")}>{t("assistants.mcp.request.noneHint")}</Empty>;
  return (
    <div className="space-y-3">
      <p className="max-w-3xl text-sm text-ink-muted">
        {canDecide
          ? t("assistants.mcp.request.adminIntro")
          : t("assistants.mcp.request.memberIntro")}
      </p>
      {error && <ErrorNote>{error}</ErrorNote>}
      <ul className="space-y-2" data-testid="mcp-requests">
        {openFirst(requests).map((request) => (
          <li
            key={request.id}
            className="flex flex-wrap items-center gap-3 border-t border-line pt-2 text-sm"
            data-testid={`mcp-request-${request.id}`}
          >
            <span className="font-medium" data-verbatim>
              {request.title}
            </span>
            {request.plugin && (
              <Badge tone="neutral">{t("assistants.plugins.request.kind")}</Badge>
            )}
            {request.url && (
              <code className="text-xs text-ink-muted">{request.url}</code>
            )}
            <RequestStatus request={request} />
            <span className="text-xs text-ink-muted">
              {request.reason ? <span data-verbatim>{request.reason} · </span> : null}
              {t("assistants.mcp.request.askedBy", {
                who: request.requested_by,
                when: relative(request.requested_at),
              })}
            </span>
            {canDecide && request.status === "requested" && (
              <span className="flex gap-2">
                <Button size="sm" tone="primary" onClick={() => onApprove(request)}>
                  {t("assistants.mcp.request.approve")}
                </Button>
                <Button size="sm" onClick={() => void refuse(request)}>
                  {t("assistants.mcp.request.refuse")}
                </Button>
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function RequestStatus({ request }: { request: McpRequest }) {
  const { t } = useMessages();
  if (request.status === "approved")
    return <Badge tone="ok">{t("assistants.mcp.request.statusApproved")}</Badge>;
  if (request.status === "refused")
    return (
      <Badge tone="danger">
        {request.decision_note
          ? t("assistants.mcp.request.statusRefusedNote", { note: request.decision_note })
          : t("assistants.mcp.request.statusRefused")}
      </Badge>
    );
  return <Badge tone="neutral">{t("assistants.mcp.request.statusWaiting")}</Badge>;
}

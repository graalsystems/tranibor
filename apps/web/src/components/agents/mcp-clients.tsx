// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useState } from "react";
import { actorSlug } from "@/components/agents/registry";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  Input,
  Select,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { relative } from "@/lib/format";
import { nextCursor } from "@/lib/paging";
import type { Agent, AgentSpec, ApiToken } from "@/lib/types";

/** What a read-only external agent may call at the door: read, search, summarise. */
export const READ_ONLY_TOOLS = [
  "list_*",
  "describe_*",
  "search_*",
  "get_*",
  "summarize_*",
];

/** An external agent's version 1: what its human can do, or only read. */
export function versionDuClient(lecture: boolean): AgentSpec {
  return lecture
    ? { mcp_servers: [{ connector: "tranibor", tools: READ_ONLY_TOOLS }] }
    : {};
}

/**
 * The caller's MCP clients (their `mcp:*` tokens, ADR 0030) and the external agent each one
 * embodies. A Claude Code that called the door appears here; registering it makes it an agent of the
 * registry, whose rights are its human's, intersected with what its version names.
 */
export function McpClients({
  org,
  clients,
  agents,
}: {
  org: string;
  clients: ApiToken[];
  agents: Agent[];
}) {
  const { t } = useMessages();
  // One request for every external agent's clients (S30-04): it was one per agent.
  // A lookup, token -> agent: it reads every page, so a client attached past the first is still recognised.
  const rattachements = useInfiniteQuery({
    queryKey: ["agent-credentials", org],
    queryFn: ({ pageParam }) =>
      api.orgAgentCredentials(org, { cursor: pageParam, limit: 200 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = rattachements;
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);
  const parSlug = new Map(agents.map((agent) => [agent.slug, agent]));
  const agentByToken = new Map<string, Agent>();
  for (const lien of rattachements.data?.pages.flatMap((page) => page.items) ??
    []) {
    const agent = lien.agent ? parSlug.get(lien.agent) : undefined;
    if (agent && lien.token_id && !lien.revoked_at)
      agentByToken.set(lien.token_id, agent);
  }
  return (
    <Card title={t("agents.mcpClients.title")}>
      <p className="mb-3 text-xs text-ink-muted">
        {t("agents.mcpClients.intro")}{" "}
        <Link href="/account#tokens">{t("agents.mcpClients.tokensLink")}</Link>.
      </p>
      {clients.length === 0 ? (
        <Empty title={t("agents.mcpClients.none")}>
          {t("agents.mcpClients.noneBody")}
        </Empty>
      ) : (
        <ul className="space-y-3" data-testid="mcp-clients">
          {clients.map((token) => (
            <ClientMcp
              key={token.id}
              org={org}
              token={token}
              agent={agentByToken.get(token.id)}
            />
          ))}
        </ul>
      )}
    </Card>
  );
}

function ClientMcp({
  org,
  token,
  agent,
}: {
  org: string;
  token: ApiToken;
  agent?: Agent;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [ouvert, setOuvert] = useState(false);
  const [slug, setSlug] = useState(() => actorSlug(token.name));
  const [nom, setNom] = useState(token.name);
  const [lecture, setLecture] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  async function enregistrer() {
    setErreur(null);
    try {
      await api.createAgent(org, {
        slug,
        kind: "external",
        display_name: nom || slug,
        spec: versionDuClient(lecture),
      });
      await api.attachAgentToken(org, slug, token.id);
      setOuvert(false);
      await client.invalidateQueries({ queryKey: ["agents", org] });
      await client.invalidateQueries({ queryKey: ["agent-credentials", org] });
    } catch (cause) {
      setErreur(
        cause instanceof Error ? cause.message : t("agents.mcpClients.refused"),
      );
    }
  }
  return (
    <li
      className="space-y-2 rounded border border-line p-3"
      data-testid={`client-${token.id}`}
    >
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="font-medium">{token.name}</span>
        {token.last_used_at ? (
          <Badge tone="ok">{t("agents.catalogue.connected")}</Badge>
        ) : (
          <Badge tone="neutral">{t("agents.mcpClients.neverCalled")}</Badge>
        )}
        <span className="text-xs text-ink-muted">
          {token.last_used_at
            ? t("agents.mcpClients.lastCall", {
                when: relative(token.last_used_at),
              })
            : t("agents.mcpClients.noCall")}
          {token.last_client ? ` · ${token.last_client}` : ""}
          {` · ${token.scopes.join(", ")}`}
          {token.project ? ` · ${token.project}` : ""}
        </span>
        <span className="ml-auto">
          {agent ? (
            <Link
              href={`/agents/${agent.slug}`}
              className="text-sm hover:underline"
            >
              {t("agents.mcpClients.actsAs", { name: agent.display_name })}
            </Link>
          ) : (
            <Button size="sm" onClick={() => setOuvert(!ouvert)}>
              {ouvert
                ? t("agents.common.cancel")
                : t("agents.mcpClients.register")}
            </Button>
          )}
        </span>
      </div>
      {ouvert && !agent && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            void enregistrer();
          }}
        >
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("agents.mcpClients.slug")}
            </span>
            <Input
              className="w-auto"
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("agents.common.name")}
            </span>
            <Input
              className="w-auto"
              value={nom}
              onChange={(e) => setNom(e.target.value)}
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("agents.mcpClients.tools")}
            </span>
            <Select
              className="w-auto"
              value={lecture ? "lecture" : "humain"}
              onChange={(e) => setLecture(e.target.value === "lecture")}
            >
              <option value="humain">
                {t("agents.mcpClients.humanTools")}
              </option>
              <option value="lecture">{t("agents.catalogue.readOnly")}</option>
            </Select>
          </label>
          <Button size="sm" type="submit" tone="accent" disabled={!slug}>
            {t("agents.mcpClients.registerShort")}
          </Button>
        </form>
      )}
      {erreur && <ErrorNote>{erreur}</ErrorNote>}
    </li>
  );
}

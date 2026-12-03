// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, Empty, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { english, type Translate } from "@/components/agents/registry";
import { TagList } from "@/components/agents/tags";
import { estClient, extrait, gateUrl } from "@/lib/integrations";
import type {
  AgentCatalogueConnection,
  AgentCatalogueEntry,
} from "@/lib/types";

/** The state of an entry in the organisation, in plain words: what the button will do. */
export function entryState(
  entry: AgentCatalogueEntry,
  t: Translate = english,
): { libelle: string; action: "install" | "update" | null } {
  if (entry.own_agent)
    return { libelle: t("agents.catalogue.ownAgent"), action: null };
  if (!entry.installed)
    return { libelle: t("agents.catalogue.notInstalled"), action: "install" };
  if (entry.update_available)
    return {
      libelle: t("agents.catalogue.updateAvailable", {
        version: entry.installed_version ?? "",
      }),
      action: "update",
    };
  return {
    libelle: t("agents.catalogue.installed", {
      version: entry.installed_version ?? "",
    }),
    action: null,
  };
}

/**
 * The platform's catalogue (ADR 0040): the review of 7 Oct found only the HR
 * coordinators in `/agents`. The agents ready to install, one per role; then the assistants that connect
 * in one click, and those that cannot yet here, with the reason.
 */
export function AgentCatalogue({ org }: { org: string }) {
  const { t } = useMessages();
  // The server filters on `kind` and pages (ADR 0206): "More" asks for the next page by its cursor.
  const catalogue = useInfiniteQuery({
    queryKey: ["agent-catalogue", org, "internal"],
    queryFn: ({ pageParam }) =>
      api.agentCataloguePage(org, {
        kind: "internal",
        cursor: pageParam,
        limit: 50,
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  if (catalogue.error) return <ErrorNote>{String(catalogue.error)}</ErrorNote>;
  const internes = catalogue.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <div>
      <p className="mb-3 max-w-3xl text-sm text-ink-muted">
        {t("agents.catalogue.intro")}
      </p>
      {!catalogue.data ? (
        <p className="text-sm text-ink-muted">
          {t("agents.catalogue.reading")}
        </p>
      ) : internes.length === 0 ? (
        <Empty title={t("agents.catalogue.empty")}>
          {t("agents.catalogue.emptyBody")}
        </Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="catalogue">
            <thead className="text-left text-xs text-ink-muted">
              <tr>
                <th className="py-1 font-normal">
                  {t("agents.catalogue.agent")}
                </th>
                <th className="py-1 font-normal">
                  {t("agents.catalogue.role")}
                </th>
                <th className="py-1 font-normal">
                  {t("agents.catalogue.whatItDoes")}
                </th>
                <th className="py-1 font-normal">
                  {t("agents.catalogue.inYourOrg")}
                </th>
                <th className="py-1 font-normal">
                  <span className="sr-only">{t("agents.common.actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {internes.map((entry) => (
                <CatalogueRow key={entry.slug} org={org} entry={entry} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {catalogue.hasNextPage && (
        <div className="mt-3">
          <Button
            size="sm"
            disabled={catalogue.isFetchingNextPage}
            onClick={() => void catalogue.fetchNextPage()}
          >
            {catalogue.isFetchingNextPage
              ? t("agents.common.reading")
              : t("agents.common.more")}
          </Button>
        </div>
      )}
    </div>
  );
}

/**
 * The assistants that connect in one click (ADR 0040): on the AI clients' page since S30-04 — the
 * agents' page is the registry, and everything about clients and tokens lives in one place.
 */
export function AiClientCatalogue({ org }: { org: string }) {
  const { t } = useMessages();
  const catalogue = useQuery({
    queryKey: ["agent-catalogue", org, "external"],
    queryFn: () => api.agentCatalogue(org, "external"),
  });
  if (catalogue.error) return <ErrorNote>{String(catalogue.error)}</ErrorNote>;
  const clients = catalogue.data ?? [];
  return (
    <Card title={t("agents.catalogue.connectClient")}>
      <p className="mb-3 max-w-3xl text-sm text-ink-muted">
        {t("agents.catalogue.clientsIntro")}
      </p>
      <ul className="space-y-2" data-testid="catalogue-clients">
        {clients.map((entry) => (
          <ClientDuCatalogue key={entry.slug} org={org} entry={entry} />
        ))}
      </ul>
    </Card>
  );
}

function CatalogueRow({
  org,
  entry,
}: {
  org: string;
  entry: AgentCatalogueEntry;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [erreur, setErreur] = useState<string | null>(null);
  const [occupe, setOccupe] = useState(false);
  const state = entryState(entry, t);
  async function agir() {
    setErreur(null);
    setOccupe(true);
    try {
      await api.installCatalogueAgent(
        org,
        entry.slug,
        state.action === "update",
      );
      await client.invalidateQueries({ queryKey: ["agent-catalogue", org] });
      await client.invalidateQueries({ queryKey: ["agents", org] });
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      );
    } finally {
      setOccupe(false);
    }
  }
  return (
    <tr
      className="border-t border-line align-top"
      data-testid={`catalogue-${entry.slug}`}
    >
      <td className="py-2 pr-2">
        {entry.installed ? (
          <Link
            href={`/agents/${entry.slug}`}
            className="font-medium hover:underline"
          >
            {entry.display_name}
          </Link>
        ) : (
          <span className="font-medium">{entry.display_name}</span>
        )}
        {entry.skills && entry.skills.length > 0 && (
          <span className="block text-xs text-ink-muted">
            {t("agents.catalogue.carries", { skills: entry.skills.join(", ") })}
          </span>
        )}
        <TagList tags={entry.tags} />
      </td>
      <td className="py-2 pr-2">
        <Badge tone="neutral">{entry.role}</Badge>
      </td>
      <td className="py-2 pr-2 text-xs text-ink-muted">{entry.summary}</td>
      <td className="py-2 pr-2 text-xs">{state.libelle}</td>
      <td className="py-2 text-right">
        {state.action && (
          <Button size="sm" onClick={() => void agir()} disabled={occupe}>
            {state.action === "update"
              ? t("agents.catalogue.update")
              : t("agents.catalogue.install")}
          </Button>
        )}
        {erreur && <ErrorNote>{erreur}</ErrorNote>}
      </td>
    </tr>
  );
}

function ClientDuCatalogue({
  org,
  entry,
}: {
  org: string;
  entry: AgentCatalogueEntry;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const infos = useQuery({
    queryKey: ["integrations"],
    queryFn: () => api.integrations(),
    staleTime: Infinity,
  });
  const [lecture, setLecture] = useState(false);
  const [connexion, setConnexion] = useState<AgentCatalogueConnection | null>(
    null,
  );
  const [erreur, setErreur] = useState<string | null>(null);
  async function connecter() {
    setErreur(null);
    try {
      setConnexion(await api.connectCatalogueClient(org, entry.slug, lecture));
      await client.invalidateQueries({ queryKey: ["agents", org] });
      await client.invalidateQueries({ queryKey: ["tokens"] });
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("agents.catalogue.connectionRefused"),
      );
    }
  }
  const id = entry.client ?? entry.slug;
  const url = infos.data ? gateUrl(infos.data.mcp_url) : "…";
  const code =
    connexion?.token && estClient(id)
      ? extrait(id, url, connexion.token.token)
      : null;
  return (
    <li
      className="space-y-2 rounded border border-line p-3"
      data-testid={`client-catalogue-${entry.slug}`}
    >
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="font-medium">{entry.display_name}</span>
        <span className="text-xs text-ink-muted">
          {entry.reach === "cloud"
            ? t("agents.catalogue.fromCloud")
            : t("agents.catalogue.fromMachine")}
        </span>
        {entry.offered ? (
          <span className="ml-auto inline-flex items-center gap-3">
            {entry.reach !== "cloud" && (
              <label className="inline-flex items-center gap-1 text-xs text-ink-muted">
                <input
                  type="checkbox"
                  checked={lecture}
                  onChange={(e) => setLecture(e.target.checked)}
                />
                {t("agents.catalogue.readOnly")}
              </label>
            )}
            <Button
              size="sm"
              onClick={() => void connecter()}
              disabled={Boolean(connexion)}
            >
              {connexion
                ? t("agents.catalogue.connected")
                : t("agents.catalogue.connect")}
            </Button>
          </span>
        ) : (
          <span className="ml-auto">
            <Badge tone="neutral">{t("agents.catalogue.notAvailable")}</Badge>
          </span>
        )}
      </div>
      {!entry.offered && entry.unavailable_reason && (
        <p className="text-xs text-ink-muted">
          {t("agents.catalogue.why", { reason: entry.unavailable_reason })}
        </p>
      )}
      {connexion?.oauth_client_id && (
        <p className="text-sm" role="status">
          {t("agents.catalogue.registered", { name: entry.display_name, url })}
        </p>
      )}
      {code && (
        <div className="space-y-1" data-testid={`extrait-${entry.slug}`}>
          <p className="text-xs text-ink-muted">
            {t("agents.catalogue.tokenOnce", { where: code.where })}
          </p>
          <pre className="overflow-x-auto rounded border border-line bg-surface-muted p-2 text-xs">
            {code.code}
          </pre>
        </div>
      )}
      {erreur && <ErrorNote>{erreur}</ErrorNote>}
    </li>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import { ProviderLogo } from "@/components/provider-logo";
import { Badge, Card, ErrorNote, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { useSession } from "@/lib/session";
import type {
  ModelProvider,
  ModelProviderCreate,
  ModelProviderKind,
  ModelProviderStatus,
} from "@/lib/types";

/** What each kind is, said where it is picked (ADR 0258 §3). `direct` is refused in staging and production. */
export const KINDS: Array<{
  value: ModelProviderKind;
  label: MessageKey;
  note: MessageKey;
}> = [
  {
    value: "litellm",
    label: "partsB.modelProviders.kind.litellm",
    note: "partsB.modelProviders.kind.litellmNote",
  },
  {
    value: "openai-compatible",
    label: "partsB.modelProviders.kind.openai",
    note: "partsB.modelProviders.kind.openaiNote",
  },
  {
    value: "openrouter",
    label: "partsB.modelProviders.kind.openrouter",
    note: "partsB.modelProviders.kind.openrouterNote",
  },
  {
    value: "direct",
    label: "partsB.modelProviders.kind.direct",
    note: "partsB.modelProviders.kind.directNote",
  },
];

export const STATUS: Record<
  ModelProviderStatus,
  { label: MessageKey; tone: "ok" | "danger" | "warn" | "neutral" }
> = {
  ok: { label: "partsB.modelProviders.status.ok", tone: "ok" },
  error: { label: "partsB.modelProviders.status.error", tone: "danger" },
  no_key: { label: "partsB.modelProviders.status.noKey", tone: "warn" },
  disabled: { label: "partsB.modelProviders.status.disabled", tone: "warn" },
  untested: { label: "partsB.modelProviders.status.untested", tone: "neutral" },
};

/** The name of a provider's kind, in words. */
export const kindLabel = (t: Translate, kind: ModelProviderKind) => {
  const known = KINDS.find((k) => k.value === kind);
  return known ? t(known.label) : kind;
};

/** The address a provider is reached at: the host its kind fixes, or the one typed. */
export const address = (t: Translate, p: ModelProvider) =>
  p.base_url ?? p.egress_host ?? t("partsB.modelProviders.addressHidden");

/** The page of one provider (rule A, ADR 0265): names are unique across the levels one sees. */
export function providerHref(name: string): string {
  return `/admin/models/providers/${encodeURIComponent(name)}`;
}

/** Where a provider is added: a page of its own (rule A, ADR 0265). */
export const NEW_PROVIDER_HREF = "/admin/models/providers/new";

export type Level = "organisation" | "platform";

/** Where a provider is read and written: an organisation's, or the platform's (ADR 0258 §2). */
export function providerCalls(level: Level, org: string) {
  const platform = level === "platform";
  return {
    key: platform ? ["providers", "platform"] : ["providers", org],
    list: () => (platform ? api.platformProviders() : api.orgProviders(org)),
    create: (b: ModelProviderCreate) =>
      platform ? api.createPlatformProvider(b) : api.createOrgProvider(org, b),
    update: (n: string, b: { enabled: boolean }) =>
      platform
        ? api.updatePlatformProvider(n, b)
        : api.updateOrgProvider(org, n, b),
    remove: (n: string) =>
      platform ? api.deletePlatformProvider(n) : api.deleteOrgProvider(org, n),
    setKey: (n: string, v: string) =>
      platform
        ? api.setPlatformProviderKey(n, v)
        : api.setOrgProviderKey(org, n, v),
    clearKey: (n: string) =>
      platform
        ? api.clearPlatformProviderKey(n)
        : api.clearOrgProviderKey(org, n),
    test: (n: string) =>
      platform ? api.testPlatformProvider(n) : api.testOrgProvider(org, n),
  };
}

/** An organisation administrator of the session's organisation: who manages its providers. */
export function useCanEditProviders(): boolean {
  const { org, orgs } = useSession();
  return (orgs ?? []).find((o) => o.slug === org)?.role === "org_admin";
}

/** The platform's own providers: the call answers 403 for anyone but a platform administrator. */
export function usePlatformProviders() {
  return useQuery({
    queryKey: ["providers", "platform"],
    queryFn: () => api.platformProviders(),
    retry: false,
  });
}

/**
 * Models > Providers (ADR 0258, D6; OR-1204A, ADR 0265): the organisation's providers as a table, and the
 * platform's beside them for a platform administrator. A row opens the provider's page, where its key is
 * typed, tested and removed; an administrator ticks rows to enable, disable or remove several at once, and
 * adds a provider on a page of its own. The key is write-only (ADR 0058): no list shows it.
 */
export function ModelProvidersPanel() {
  const { org } = useSession();
  const { t } = useMessages();
  const canEdit = useCanEditProviders();
  const platform = usePlatformProviders();
  return (
    <div className="space-y-6">
      <ProviderList
        level="organisation"
        org={org}
        canEdit={canEdit}
        canAdd={canEdit || Boolean(platform.data)}
        title={t("partsB.modelProviders.titleOrg", { org })}
      />
      {platform.data && (
        <ProviderList
          level="platform"
          org={org}
          canEdit
          canAdd={false}
          title={t("partsB.modelProviders.titlePlatform")}
        />
      )}
    </div>
  );
}

function ProviderList({
  level,
  org,
  canEdit,
  canAdd,
  title,
}: {
  level: Level;
  org: string;
  canEdit: boolean;
  canAdd: boolean;
  title: string;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const at = providerCalls(level, org);
  const list = useQuery({ queryKey: at.key, queryFn: at.list, retry: false });
  const [error, setError] = useState<string | null>(null);
  if (list.error || !list.data)
    return (
      <ReadState lecture={list} quoi={t("partsB.modelProviders.readWhat")} />
    );
  // An organisation sees the platform's providers in its own list: they are shown, never edited, there.
  const items = list.data.items.filter(
    (p) => p.level === level || level === "organisation",
  );
  const refresh = async () => {
    await client.invalidateQueries({ queryKey: ["providers"] });
    await client.invalidateQueries({ queryKey: ["model-catalogue"] });
  };
  const notOurs = (rows: ModelProvider[]) => rows.some((p) => p.level !== level);
  const names = (rows: ModelProvider[]) => rows.map((p) => p.name).join(", ");
  const setEnabled = async (rows: ModelProvider[], enabled: boolean) => {
    setError(null);
    try {
      await Promise.all(
        rows
          .filter((p) => p.enabled !== enabled)
          .map((p) => at.update(p.name, { enabled })),
      );
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("partsB.modelProviders.refused"));
    } finally {
      await refresh();
    }
  };
  const columns: DataColumn<ModelProvider>[] = [
    {
      key: "name",
      header: t("partsB.modelProviders.col.name"),
      cell: (p) => (
        <span className="flex items-center gap-2" data-testid={`provider-${p.name}`}>
          <ProviderLogo
            provider={p.kind === "openrouter" ? "openrouter" : p.display_name || p.name}
          />
          <span>
            <span className="block" data-verbatim>
              {p.display_name || p.name}
            </span>
            <span className="block font-mono text-xs font-normal text-ink-muted" data-verbatim>
              {p.name}
            </span>
          </span>
        </span>
      ),
      sortValue: (p) => p.display_name || p.name,
    },
    {
      key: "kind",
      header: t("partsB.modelProviders.kind"),
      cell: (p) => <span className="text-xs">{kindLabel(t, p.kind)}</span>,
      sortValue: (p) => kindLabel(t, p.kind),
    },
    {
      key: "status",
      header: t("partsB.modelProviders.col.status"),
      cell: (p) => (
        <span className="flex flex-wrap items-center gap-1">
          <Badge tone={STATUS[p.status].tone} data-testid={`status-${p.name}`}>
            {t(STATUS[p.status].label)}
          </Badge>
          {p.level === "platform" && level === "organisation" && (
            <Badge tone="neutral">{t("partsB.modelProviders.platform")}</Badge>
          )}
        </span>
      ),
      sortValue: (p) => t(STATUS[p.status].label),
    },
    {
      key: "servedThrough",
      header: t("partsB.modelProviders.servedThrough"),
      cell: (p) => (
        <span className="text-xs" data-testid={`served-through-${p.name}`}>
          {t(
            p.served_through === "gateway"
              ? "partsB.modelProviders.servedGatewayShort"
              : "partsB.modelProviders.servedDirectShort",
          )}
        </span>
      ),
      sortValue: (p) => p.served_through ?? "direct",
    },
    {
      key: "address",
      header: t("partsB.modelProviders.address"),
      cell: (p) => (
        <span className="break-all font-mono text-xs" data-verbatim>
          {address(t, p)}
        </span>
      ),
      sortValue: (p) => p.base_url ?? p.egress_host,
    },
    {
      key: "key",
      header: t("partsB.modelProviders.key"),
      cell: (p) => (
        <span className="text-xs" data-testid={`key-${p.name}`}>
          {t(p.key.set ? "partsB.modelProviders.keySetShort" : "partsB.modelProviders.keyNotSet")}
        </span>
      ),
      sortValue: (p) => (p.key.set ? 1 : 0),
    },
    {
      key: "models",
      header: t("partsB.modelProviders.models"),
      cell: (p) => p.model_count ?? 0,
      sortValue: (p) => p.model_count ?? 0,
      align: "right",
    },
  ];
  return (
    <Card title={title} data-testid={`providers-${level}`}>
      <div className="space-y-4 text-sm">
        {level === "organisation" && (
          <p className="text-ink-muted">{t("partsB.modelProviders.intro")}</p>
        )}
        <DataTable
          rows={items}
          columns={columns}
          rowKey={(p) => `${p.level}/${p.name}`}
          searchText={(p) =>
            [p.name, p.display_name, kindLabel(t, p.kind), p.base_url, p.egress_host]
              .filter(Boolean)
              .join(" ")
          }
          searchPlaceholder={t("partsB.modelProviders.search")}
          rowHref={(p) => providerHref(p.name)}
          createHref={canAdd ? NEW_PROVIDER_HREF : undefined}
          createLabel={t("partsB.modelProviders.add")}
          bulkActions={
            canEdit
              ? [
                  {
                    key: "enable",
                    label: t("partsB.modelProviders.enable"),
                    disabled: notOurs,
                    run: (rows) => setEnabled(rows, true),
                  },
                  {
                    key: "disable",
                    label: t("partsB.modelProviders.disable"),
                    disabled: notOurs,
                    run: (rows) => setEnabled(rows, false),
                  },
                  {
                    key: "remove",
                    label: t("partsB.modelProviders.remove"),
                    tone: "danger",
                    disabled: notOurs,
                    confirm: (rows) =>
                      t("partsB.modelProviders.removeQuestion", { names: names(rows) }),
                    run: async (rows) => {
                      try {
                        await Promise.all(rows.map((p) => at.remove(p.name)));
                      } finally {
                        await refresh();
                      }
                    },
                  },
                ]
              : undefined
          }
          empty={t("partsB.modelProviders.none")}
          caption={title}
          initialSort={{ key: "name", direction: "asc" }}
        />
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

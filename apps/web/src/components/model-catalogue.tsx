// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { Confirmation } from "@/components/confirmed-gesture";
import { DataTable, type DataColumn } from "@/components/data-table";
import {
  Alert,
  Badge,
  Button,
  Card,
  ErrorNote,
  ReadState,
  Select,
} from "@/components/ui";
import { ModelLabel, modelLabelParts } from "@/components/model-label";
import { Modalities, UsableFor } from "@/components/models/model-badges";
import { providerHref } from "@/components/model-providers";
import { ProviderLogo, providerMark } from "@/components/provider-logo";
import { ApiError, api } from "@/lib/api";
import { translate, useMessages } from "@/lib/i18n";
import { CLASS_LABEL } from "@/lib/library-model-words";
import { DATA_CLASSES, modalitiesOf } from "@/lib/library-models";
import {
  GATEWAY_FILTER,
  entriesHref,
  entryFiltersOf,
  entryIsFree,
  entryMatches,
  reachOf,
  type EntryFilters,
} from "@/lib/model-facts";
import { entryModel } from "@/lib/model-resolution";
import type { Translate } from "@/lib/next-step";
import { useSession } from "@/lib/session";
import type {
  ModelCatalogueEntry,
  ModelCuratePreview,
  ModelTiers,
  UsableModel,
} from "@/lib/types";

/** The stage roles a model can be limited to (empty: every role). */
export const STAGE_ROLES = [
  "triage",
  "refine",
  "plan",
  "implement",
  "verify",
  "review",
  "fix_ci",
  "address_review",
  "release_notes",
  "verify_prod",
  "custom",
] as const;
export const USAGES = [
  "agent",
  "embed",
  "distill",
  "eval",
  "route",
  "decide",
  "ocr",
  "rerank",
] as const;
export const TIERS = [
  "cheap",
  "standard",
  "strong",
  "aux",
  "embed",
  "local",
] as const;

const english: Translate = (key, values) => translate("en", key, values);

/** What a gateway that cannot cap a key means for the budget, said where the gateway is named. */
export const NO_HARD_BUDGET = translate(
  "en",
  "partsB.modelCatalogue.noHardBudget",
);

/** A date as the catalogue says it, or "never". */
export const when = (t: Translate, iso?: string | null) =>
  iso ? new Date(iso).toLocaleDateString() : t("partsB.modelCatalogue.never");
/** The price per 1k tokens (in / out): the override, else the gateway's, else "no price". */
export const price = (t: Translate, entry: ModelCatalogueEntry) =>
  entry.price_override
    ? `${entry.price_override.input_per_1k} / ${entry.price_override.output_per_1k}`
    : entry.gateway?.input_cost_per_1k != null ||
        entry.gateway?.output_cost_per_1k != null
      ? `${entry.gateway?.input_cost_per_1k ?? "?"} / ${entry.gateway?.output_cost_per_1k ?? "?"}`
      : t("partsB.modelCatalogue.noPrice");

/** A context window as people say it: 200000 is "200k tokens", 1000000 is "1M tokens". */
export function contextWindow(tokens: number, t: Translate = english): string {
  if (tokens >= 1_000_000)
    return t("partsB.modelCatalogue.tokens", {
      n: `${+(tokens / 1_000_000).toFixed(2)}M`,
    });
  if (tokens >= 1_000)
    return t("partsB.modelCatalogue.tokens", {
      n: `${+(tokens / 1_000).toFixed(1)}k`,
    });
  return t("partsB.modelCatalogue.tokens", { n: tokens });
}

export function ModelCataloguePanel() {
  const { org, orgs } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const catalogue = useQuery({
    queryKey: ["model-catalogue", org],
    queryFn: () => api.modelCatalogue(org),
    retry: false,
  });
  const canEdit =
    (orgs ?? []).find((o) => o.slug === org)?.role === "org_admin";
  // Whose gateway this is (S44-04): the organisation's own connector of kind `gateway`, else the deployment's.
  const connectors = useQuery({
    queryKey: ["org-connectors", org, "gateway"],
    queryFn: () => api.orgConnectors(org, { kind: "gateway", limit: 200 }),
    select: (page) => page.items,
    retry: false,
  });
  const own = (connectors.data ?? []).find((c) => c.kind === "gateway");
  // In `open` mode every model the gateway lists is usable, synced or not (S44-04): the page showed
  // only the catalogue's rows, so a catalogue never synced read as "no model at all".
  const open = catalogue.data?.mode === "open";
  const usable = useQuery({
    queryKey: ["usable-models", org, "page"],
    queryFn: () => api.usableModels(org),
    retry: false,
    enabled: open,
  });
  // The declared providers an administrator may sync from (S106-18, ADR 0350 §7): the platform's gateway or one of them.
  const providers = useQuery({
    queryKey: ["providers", org],
    queryFn: () => api.orgProviders(org),
    select: (page) => page.items,
    retry: false,
    enabled: canEdit,
  });
  const [syncFrom, setSyncFrom] = useState("");
  const [refusedSync, setRefusedSync] = useState<{ provider: string; text: string } | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<ModelCuratePreview | null>(null);

  async function act(gesture: () => Promise<unknown>, done?: string) {
    setError(null);
    setMessage(null);
    try {
      await gesture();
      if (done) setMessage(done);
      await client.invalidateQueries({ queryKey: ["model-catalogue", org] });
      await client.invalidateQueries({ queryKey: ["usable-models", org] });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("partsB.modelCatalogue.refused"),
      );
    }
  }

  if (catalogue.error || !catalogue.data) {
    return (
      <ReadState
        lecture={catalogue}
        quoi={t("partsB.modelCatalogue.readWhat")}
      />
    );
  }
  const data = catalogue.data;
  const enabled = data.entries.filter((e) => e.enabled);
  const lastSync = data.entries
    .map((e) => e.last_seen_at)
    .filter((at): at is string => !!at)
    .sort()
    .at(-1);
  /** What `platform/<tier>` runs, by the provider's model name, read from the catalogue entry of that alias. */
  const aliasTarget = (tier: string) => {
    const entry = data.entries.find((e) => e.model_name === `platform/${tier}`);
    return entry && hasFacts(entry) ? modelName(entry) : null;
  };
  const hardBudget = (data.gateway.capabilities ?? []).includes("hard_budget");

  async function setMode(mode: "open" | "curated") {
    await act(
      () =>
        api.putModelCatalogueSettings(org, {
          mode,
          tiers: tiersBody(data.tiers),
        }),
      t(
        mode === "open"
          ? "partsB.modelCatalogue.modeSetOpen"
          : "partsB.modelCatalogue.modeSetCurated",
      ),
    );
  }

  /** Sync the platform's gateway (no body) or one declared provider (`{provider}`), whose entries arrive disabled. */
  async function sync(provider: string) {
    setError(null);
    setMessage(null);
    setRefusedSync(null);
    try {
      const r = provider
        ? await api.syncModelCatalogue(org, provider)
        : await api.syncModelCatalogue(org);
      setMessage(
        t(provider ? "partsB.modelCatalogue.syncedProvider" : "partsB.modelCatalogue.synced", {
          added: r.added,
          missing: r.missing,
          seen: r.seen,
          provider,
        }),
      );
      await client.invalidateQueries({ queryKey: ["model-catalogue", org] });
      await client.invalidateQueries({ queryKey: ["usable-models", org] });
    } catch (cause) {
      const text = cause instanceof Error ? cause.message : t("partsB.modelCatalogue.refused");
      // A provider that is disabled, has no key or fails its test: the API's sentence, and where to mend it.
      if (provider && cause instanceof ApiError && cause.status === 409) setRefusedSync({ provider, text });
      else setError(text);
    }
  }

  return (
    <div className="space-y-6">
      <Card title={t("partsB.modelCatalogue.gateway")}>
        <div className="space-y-2 text-sm" data-testid="gateway">
          <p data-testid="gateway-owner">
            {own ? (
              <>
                {t("partsB.modelCatalogue.ownGatewayBefore")}{" "}
                <span className="font-mono" data-verbatim>
                  {own.name}
                </span>{" "}
                (<span className="font-mono">{data.gateway.type}</span>)
                {t("partsB.modelCatalogue.ownGatewayAfter")}{" "}
                <Link href="/connectors/installed">
                  {t("partsB.modelCatalogue.manageIt")}
                </Link>
                .
              </>
            ) : (
              <>
                {t("partsB.modelCatalogue.sharedGatewayBefore")}{" "}
                <span className="font-mono">{data.gateway.type}</span>
                {t("partsB.modelCatalogue.sharedGatewayAfter")}
              </>
            )}
          </p>
          {/* Owner review of 2026-11-03: which gateway, and where it is set, were not on the page. */}
          <dl
            className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1"
            data-testid="gateway-facts"
          >
            <dt className="text-xs text-ink-muted">
              {t("partsB.modelCatalogue.address")}
            </dt>
            <dd className="min-w-0 break-all font-mono" data-verbatim>
              {data.gateway.base_url ?? (
                <span className="font-sans text-ink-muted">
                  {t("partsB.modelCatalogue.addressHidden")}
                </span>
              )}
            </dd>
            <dt className="text-xs text-ink-muted">
              {t("partsB.modelCatalogue.setIn")}
            </dt>
            <dd data-testid="gateway-source">
              {own || data.gateway.source === "organisation" ? (
                <>
                  {t("partsB.modelCatalogue.setInOrg")}{" "}
                  <Link href="/connectors/installed">
                    {t("partsB.modelCatalogue.installedConnectors")}
                  </Link>
                </>
              ) : (
                <>
                  {t("partsB.modelCatalogue.setInEnv")} (
                  <span className="font-mono">TRANIBOR_GATEWAY_TYPE</span>,{" "}
                  <span className="font-mono">TRANIBOR_GATEWAY_URL</span>)
                  {t("partsB.modelCatalogue.setInEnvAfter")}
                </>
              )}
            </dd>
          </dl>
          {!own && canEdit && (
            <p className="text-xs text-ink-muted">
              <Link href="/connectors/installed/new?type=gateway/litellm#declare">
                {t("partsB.modelCatalogue.connectOwn")}
              </Link>{" "}
              {t("partsB.modelCatalogue.connectOwnDetail")}{" "}
              <Link href="/admin/egress">
                {t("partsB.modelCatalogue.network")}
              </Link>
              {t("partsB.modelCatalogue.connectOwnAfter")}
            </p>
          )}
          <p className="flex flex-wrap gap-2">
            {(data.gateway.capabilities ?? []).length === 0 ? (
              <span className="text-ink-muted">
                {t("partsB.modelCatalogue.noCapability")}
              </span>
            ) : (
              (data.gateway.capabilities ?? []).map((c) => (
                <Badge key={c} tone="neutral">
                  {c}
                </Badge>
              ))
            )}
          </p>
          {!hardBudget && (
            <Alert tone="warn">{t("partsB.modelCatalogue.noHardBudget")}</Alert>
          )}
          <p className="text-xs text-ink-muted" data-testid="facts-as-of">
            {lastSync
              ? t("partsB.modelCatalogue.factsAsOf", {
                  when: when(t, lastSync),
                })
              : t("partsB.modelCatalogue.factsNone")}
          </p>
        </div>
      </Card>

      {message && (
        <p role="status" className="text-sm text-ink-muted">
          {message}
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      {refusedSync && (
        <ErrorNote>
          <span data-testid="sync-refused">{refusedSync.text}</span>{" "}
          <Link href={providerHref(refusedSync.provider)}>
            {t("partsB.modelCatalogue.openProvider", { provider: refusedSync.provider })}
          </Link>
        </ErrorNote>
      )}

      <Card title={t("partsB.modelCatalogue.mode")}>
        <div className="space-y-3 text-sm">
          <p>
            <strong>
              {data.mode === "open"
                ? t("partsB.modelCatalogue.open")
                : t("partsB.modelCatalogue.curated")}
              .
            </strong>{" "}
            {data.mode === "open"
              ? t("partsB.modelCatalogue.openDetail")
              : t("partsB.modelCatalogue.curatedDetail")}
          </p>
          {canEdit && data.mode === "open" && !preview && (
            <Button
              onClick={() =>
                void act(async () =>
                  setPreview(await api.previewModelCuration(org)),
                )
              }
              title={t("partsB.modelCatalogue.previewTitle")}
            >
              {t("partsB.modelCatalogue.switchToCuratedEllipsis")}
            </Button>
          )}
          {canEdit && data.mode === "open" && preview && (
            <Confirmation
              ton="primary"
              confirmer={t("partsB.modelCatalogue.switchToCurated")}
              question={
                <span data-testid="curation-preview">
                  {preview.refused?.length
                    ? t(
                        preview.refused.length > 1
                          ? "partsB.modelCatalogue.wouldRefuseMany"
                          : "partsB.modelCatalogue.wouldRefuseOne",
                        {
                          count: preview.refused.length,
                          uses: preview.refused
                            .map((r) =>
                              t(
                                r.kind === "agent"
                                  ? "partsB.modelCatalogue.refusedAgent"
                                  : "partsB.modelCatalogue.refusedProfile",
                                {
                                  ref: r.ref,
                                  model: r.model,
                                },
                              ),
                            )
                            .join(", "),
                        },
                      )
                    : t("partsB.modelCatalogue.nothingRefused")}
                </span>
              }
              action={() =>
                api.putModelCatalogueSettings(org, {
                  mode: "curated",
                  tiers: tiersBody(data.tiers),
                })
              }
              onDone={() => {
                setPreview(null);
                setMessage(t("partsB.modelCatalogue.modeSetCurated"));
                void client.invalidateQueries({
                  queryKey: ["model-catalogue", org],
                });
              }}
              onAnnuler={() => setPreview(null)}
            />
          )}
          {canEdit && data.mode === "curated" && (
            <Button onClick={() => void setMode("open")}>
              {t("partsB.modelCatalogue.switchBack")}
            </Button>
          )}
        </div>
      </Card>

      <Card title={t("partsB.modelCatalogue.tiers")}>
        <div className="space-y-2 text-sm">
          <p className="text-ink-muted">
            {t("partsB.modelCatalogue.tiersDetail")}
          </p>
          <div className="grid gap-2 sm:grid-cols-2">
            {TIERS.map((tier) => (
              <label
                key={tier}
                className="flex items-center justify-between gap-3"
              >
                <span className="font-mono text-xs">{tier}</span>
                <span className="flex min-w-0 flex-col items-end gap-1">
                  <Select
                    aria-label={t("partsB.modelCatalogue.tierModel", { tier })}
                    value={data.tiers[tier] ?? ""}
                    disabled={!canEdit}
                    onChange={(e) =>
                      void act(
                        () =>
                          api.putModelCatalogueSettings(org, {
                            mode: data.mode,
                            tiers: {
                              ...tiersBody(data.tiers),
                              [tier]: e.target.value || null,
                            },
                          }),
                        t("partsB.modelCatalogue.tierSaved", { tier }),
                      )
                    }
                    className="w-64 min-w-0"
                  >
                    <option value="">
                      {t("partsB.modelCatalogue.platformAlias")}
                    </option>
                    {enabled.map((e) => (
                      <option key={e.id} value={e.model_name}>
                        {e.display_name || e.model_name}
                      </option>
                    ))}
                  </Select>
                  {!data.tiers[tier] && (
                    <span
                      className="max-w-64 break-words text-right text-xs text-ink-muted"
                      data-testid={`tier-alias-${tier}`}
                    >
                      {aliasTarget(tier) ? (
                        <>
                          {t("partsB.modelCatalogue.aliasRuns", {
                            alias: `platform/${tier}`,
                          })}{" "}
                          <span data-verbatim>{aliasTarget(tier)}</span>
                        </>
                      ) : (
                        t("partsB.modelCatalogue.aliasNotSynced", {
                          alias: `platform/${tier}`,
                        })
                      )}
                    </span>
                  )}
                </span>
              </label>
            ))}
          </div>
        </div>
      </Card>

      <Card
        title={t("partsB.modelCatalogue.models")}
        action={
          canEdit && (
            <span className="flex flex-wrap items-center gap-2">
              <Select
                aria-label={t("partsB.modelCatalogue.syncSource")}
                value={syncFrom}
                onChange={(event) => setSyncFrom(event.target.value)}
                className="w-56 min-w-0"
              >
                <option value="">{t("partsB.modelCatalogue.syncGateway")}</option>
                {(providers.data ?? []).map((p) => (
                  <option key={`${p.level}/${p.name}`} value={p.name}>
                    {p.display_name || p.name}
                  </option>
                ))}
              </Select>
              <Button tone="accent" onClick={() => void sync(syncFrom)}>
                {syncFrom
                  ? t("partsB.modelCatalogue.syncFrom", { provider: syncFrom })
                  : t("partsB.modelCatalogue.sync")}
              </Button>
            </span>
          )
        }
      >
        <div className="space-y-4">
          <ModelEntriesTable
            entries={data.entries}
            canEdit={canEdit}
            org={org}
            act={act}
            empty={
              <span data-testid="no-models">
                {t("partsB.modelCatalogue.noModels")}{" "}
                {canEdit
                  ? t("partsB.modelCatalogue.noModelsAdmin")
                  : t("partsB.modelCatalogue.noModelsMember")}
              </span>
            }
          />
        </div>
      </Card>

      {open && (
        <ListedByTheGateway
          usable={usable}
          entries={data.entries}
          canEdit={canEdit}
        />
      )}
    </div>
  );
}

/**
 * What the gateway lists that the catalogue does not hold yet: usable now in `open` mode (S44-04).
 * A sync brings them into the catalogue, where their roles, usages and price are set.
 */
function ListedByTheGateway({
  usable,
  entries,
  canEdit,
}: {
  usable: {
    data: UsableModel[] | undefined;
    error: unknown;
    fetchStatus: string;
    refetch: () => unknown;
    isRefetching?: boolean;
  };
  entries: ModelCatalogueEntry[];
  canEdit: boolean;
}) {
  const { t } = useMessages();
  const known = new Set(entries.map((e) => e.model_name));
  const listed = (usable.data ?? []).filter((m) => !known.has(m.model_name));
  if (usable.data && listed.length === 0 && entries.length > 0) return null;
  return (
    <Card title={t("partsB.modelCatalogue.listed")}>
      <div className="space-y-3 text-sm">
        <ReadState
          lecture={usable}
          quoi={t("partsB.modelCatalogue.readListed")}
        />
        {usable.data && listed.length === 0 && (
          <p className="text-ink-muted" data-testid="gateway-lists-nothing">
            {t("partsB.modelCatalogue.listsNothing")}{" "}
            {canEdit
              ? t("partsB.modelCatalogue.listsNothingAdmin")
              : t("partsB.modelCatalogue.listsNothingMember")}
          </p>
        )}
        {listed.length > 0 && (
          <>
            <p className="text-ink-muted">
              {t("partsB.modelCatalogue.usableNow")}
              {canEdit ? ` ${t("partsB.modelCatalogue.usableNowAdmin")}` : ""}
            </p>
            <ul className="space-y-1" data-testid="gateway-listed">
              {listed.map((m) => (
                <li
                  key={m.model_name}
                  className="flex flex-wrap items-center gap-2"
                >
                  <ProviderLogo provider={m.provider} size="sm" />
                  <span className="font-mono text-xs" data-verbatim>
                    {m.model_name}
                  </span>
                  {m.provider && (
                    <span className="text-xs text-ink-muted">
                      {t("partsB.modelCatalogue.via", { provider: m.provider })}
                    </span>
                  )}
                  {m.input_cost_per_1k != null &&
                    m.output_cost_per_1k != null && (
                      <span className="text-xs text-ink-muted">
                        {t("partsB.modelCatalogue.per1k", {
                          input: m.input_cost_per_1k,
                          output: m.output_cost_per_1k,
                        })}
                      </span>
                    )}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </Card>
  );
}

/** The tiers as the API takes them back: every key present. */
function tiersBody(tiers: ModelTiers): ModelTiers {
  return Object.fromEntries(
    TIERS.map((tier) => [tier, tiers[tier] ?? null]),
  ) as ModelTiers;
}

/** The page of one catalogue entry, where its settings are changed (rule A, ADR 0265). */
export function modelEntryHref(id: string): string {
  return `/admin/models/${encodeURIComponent(id)}`;
}

/** Where an administrator adds a model by hand: a page of its own (rule A, ADR 0265). */
export const NEW_MODEL_HREF = "/admin/models/new";

/** What serves an entry: the provider its entry names, else the organisation's gateway. */
export function servedBy(t: Translate, entry: Pick<ModelCatalogueEntry, "provider_name">): string {
  return entry.provider_name ?? t("partsB.modelCatalogue.orgGateway");
}

/**
 * The catalogue's models as a table (OR-1204A, ADR 0265): searchable, sortable, in pages. A row opens the
 * entry's page, where its provider, price, roles and usages are changed; an administrator ticks rows to
 * enable, disable or remove several at once (only a model added by hand can be removed: a synced one comes
 * back at the next sync), and adds a model by hand on a page of its own.
 */
function ModelEntriesTable({
  entries,
  canEdit,
  org,
  act,
  empty,
}: {
  entries: ModelCatalogueEntry[];
  canEdit: boolean;
  org: string;
  act: (gesture: () => Promise<unknown>, done?: string) => Promise<void>;
  empty: ReactNode;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  const query = useSearchParams();
  const filters = entryFiltersOf(query);
  const shown = entries.filter((entry) => entryMatches(entry, filters));
  const show = (next: Partial<EntryFilters>) =>
    router.replace(entriesHref({ ...filters, ...next }), { scroll: false });
  const served = [...new Set(entries.flatMap((e) => e.provider_name ?? []))].sort();
  const tagged = [...new Set(entries.flatMap((e) => e.tags ?? []))].sort();
  const names = (rows: ModelCatalogueEntry[]) =>
    rows.map((e) => e.model_name).join(", ");
  const setEnabled = (rows: ModelCatalogueEntry[], enabled: boolean) =>
    act(
      () =>
        Promise.all(
          rows
            .filter((e) => e.enabled !== enabled)
            .map((e) => api.updateModelCatalogueEntry(org, e.id, { enabled })),
        ),
      t(
        enabled
          ? "partsB.modelCatalogue.bulkEnabled"
          : "partsB.modelCatalogue.bulkDisabled",
        { models: names(rows) },
      ),
    );
  const columns: DataColumn<ModelCatalogueEntry>[] = [
    {
      key: "model",
      header: t("partsB.modelCatalogue.col.model"),
      cell: (entry) => (
        <span data-testid={`model-${entry.model_name}`} className="block">
          <ModelLabel row={entryModel(entry)} />
          {entry.source === "manual" && (
            <Badge tone="neutral">{t("partsB.modelCatalogue.byHand")}</Badge>
          )}
          <ModelFacts entry={entry} />
          {(entry.tags ?? []).length > 0 && (
            <span className="mt-1 flex flex-wrap gap-1" data-testid={`tags-${entry.model_name}`}>
              {(entry.tags ?? []).map((tag) => (
                <Badge key={tag} tone="neutral" variant="soft">
                  <span data-verbatim>{tag}</span>
                </Badge>
              ))}
            </span>
          )}
        </span>
      ),
      sortValue: (entry) => modelName(entry),
    },
    {
      key: "vendor",
      header: t("partsB.modelCatalogue.col.vendor"),
      cell: (entry) => (
        <span className="text-xs" data-testid={`vendor-${entry.model_name}`}>
          {vendorOf(entry) ?? "—"}
        </span>
      ),
      sortValue: (entry) => vendorOf(entry),
    },
    {
      key: "provider",
      header: t("partsB.modelCatalogue.col.servedBy"),
      cell: (entry) => <ServedBy entry={entry} />,
      sortValue: (entry) => entry.provider_name,
    },
    {
      key: "enabled",
      header: t("partsB.modelCatalogue.grant.column"),
      cell: (entry) => <EnabledFor entry={entry} />,
      sortValue: (entry) => ["nobody", "some", "everyone"].indexOf(reachOf(entry)),
    },
    {
      key: "price",
      header: t("partsB.modelCatalogue.col.price"),
      cell: (entry) => (
        <span className="flex flex-wrap items-center gap-1 text-xs">
          <span className="text-ink-muted">{price(t, entry)}</span>
          {entryIsFree(entry) && (
            <Badge tone="ok" data-testid={`free-${entry.model_name}`}>
              {t("partsB.libraryModels.free")}
            </Badge>
          )}
        </span>
      ),
      sortValue: (entry) =>
        entry.price_override?.input_per_1k ??
        entry.gateway?.input_cost_per_1k ??
        null,
    },
    {
      key: "reads",
      header: t("partsB.libraryModels.col.reads"),
      cell: (entry) => (
        <span className="flex flex-col gap-1 text-xs" data-testid={`reads-${entry.model_name}`}>
          <Modalities label={t("partsB.libraryModels.reads")} kinds={modalitiesOf(entry.gateway?.input_modalities)} />
          <Modalities label={t("partsB.libraryModels.writes")} kinds={modalitiesOf(entry.gateway?.output_modalities)} />
        </span>
      ),
    },
    {
      key: "usableFor",
      header: t("partsB.libraryModels.col.usableFor"),
      cell: (entry) => (
        <span className="text-xs" data-testid={`classes-${entry.model_name}`}>
          <UsableFor classes={entry.allowed_classes} />
        </span>
      ),
      sortValue: (entry) => (entry.allowed_classes ? entry.allowed_classes.length : null),
    },
    {
      key: "roles",
      header: t("partsB.modelCatalogue.col.roles"),
      cell: (entry) => (
        <span className="text-xs">
          {(entry.allowed_roles ?? []).length
            ? (entry.allowed_roles ?? []).join(", ")
            : t("partsB.modelCatalogue.allRoles")}
        </span>
      ),
      sortValue: (entry) => (entry.allowed_roles ?? []).join(", "),
    },
    {
      key: "usages",
      header: t("partsB.modelCatalogue.col.usages"),
      cell: (entry) => (
        <span className="text-xs">{(entry.usages ?? []).join(", ") || "—"}</span>
      ),
      sortValue: (entry) => (entry.usages ?? []).join(", "),
    },
    {
      key: "seen",
      header: t("partsB.modelCatalogue.col.seen"),
      cell: (entry) => <SeenState entry={entry} />,
      sortValue: (entry) => entry.missing_since ?? entry.last_seen_at,
    },
  ];
  return (
    <DataTable
      rows={shown}
      columns={columns}
      rowKey={(entry) => entry.id}
      toolbar={
        <div className="flex flex-wrap gap-2">
          <Select
            aria-label={t("partsB.modelCatalogue.filter.provider")}
            value={filters.provider}
            onChange={(event) => show({ provider: event.target.value })}
          >
            <option value="">{t("partsB.modelCatalogue.filter.providerAll")}</option>
            <option value={GATEWAY_FILTER}>{t("partsB.modelCatalogue.orgGateway")}</option>
            {served.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </Select>
          <Select
            aria-label={t("partsB.modelCatalogue.filter.price")}
            value={filters.price}
            onChange={(event) => show({ price: event.target.value as EntryFilters["price"] })}
          >
            <option value="">{t("partsB.libraryModels.filter.priceAll")}</option>
            <option value="free">{t("partsB.libraryModels.filter.free")}</option>
            <option value="paid">{t("partsB.libraryModels.filter.paid")}</option>
          </Select>
          <Select
            aria-label={t("partsB.modelCatalogue.filter.class")}
            value={filters.dataClass}
            onChange={(event) => show({ dataClass: event.target.value as EntryFilters["dataClass"] })}
          >
            <option value="">{t("partsB.libraryModels.filter.classAll")}</option>
            {DATA_CLASSES.map((c) => (
              <option key={c} value={c}>
                {t(CLASS_LABEL[c])}
              </option>
            ))}
          </Select>
          <Select
            aria-label={t("partsB.modelCatalogue.grant.column")}
            value={filters.grant}
            onChange={(event) => show({ grant: event.target.value as EntryFilters["grant"] })}
          >
            <option value="">{t("partsB.modelCatalogue.grant.filterAll")}</option>
            <option value="everyone">{t("partsB.modelCatalogue.grant.everyone")}</option>
            <option value="some">{t("partsB.modelCatalogue.grant.some")}</option>
            <option value="nobody">{t("partsB.modelCatalogue.grant.nobody")}</option>
          </Select>
          <Select
            aria-label={t("partsB.modelCatalogue.filter.tag")}
            value={filters.tag}
            onChange={(event) => show({ tag: event.target.value })}
          >
            <option value="">{t("partsB.modelCatalogue.filter.tagAll")}</option>
            {[...new Set([...tagged, ...(filters.tag ? [filters.tag] : [])])].map((tag) => (
              <option key={tag} value={tag}>
                {tag}
              </option>
            ))}
          </Select>
        </div>
      }
      searchText={(entry) =>
        [
          ...(entry.tags ?? []),
          entry.model_name,
          entry.display_name,
          modelName(entry),
          vendorOf(entry),
          entry.provider_name,
          entry.gateway?.provider,
          entry.gateway?.upstream_model,
          entry.gateway?.provider_model,
        ]
          .filter(Boolean)
          .join(" ")
      }
      searchPlaceholder={t("partsB.modelCatalogue.search")}
      rowHref={(entry) => modelEntryHref(entry.id)}
      createHref={canEdit ? NEW_MODEL_HREF : undefined}
      createLabel={t("partsB.modelCatalogue.addModel")}
      bulkActions={
        canEdit
          ? [
              {
                key: "enable",
                label: t("partsB.modelCatalogue.bulkEnable"),
                run: (rows) => setEnabled(rows, true),
              },
              {
                key: "disable",
                label: t("partsB.modelCatalogue.bulkDisable"),
                run: (rows) => setEnabled(rows, false),
              },
              {
                key: "remove",
                label: t("partsB.modelCatalogue.remove"),
                tone: "danger",
                // A synced model comes back at the next sync: only one added by hand is removed.
                disabled: (rows) => rows.some((e) => e.source !== "manual"),
                confirm: (rows) =>
                  t("partsB.modelCatalogue.removeQuestion", {
                    models: names(rows),
                  }),
                run: async (rows) => {
                  try {
                    await Promise.all(
                      rows.map((e) => api.deleteModelCatalogueEntry(org, e.id)),
                    );
                  } finally {
                    await client.invalidateQueries({
                      queryKey: ["model-catalogue", org],
                    });
                  }
                },
              },
            ]
          : undefined
      }
      empty={entries.length > 0 ? t("partsB.modelCatalogue.noMatch") : empty}
      caption={t("partsB.modelCatalogue.models")}
      initialSort={{ key: "model", direction: "asc" }}
    />
  );
}

/** Whether the gateway said anything about an entry at its last sync. */
const hasFacts = (entry: ModelCatalogueEntry) =>
  !!(entry.gateway?.upstream_model?.trim() || entry.gateway?.provider_model?.trim());

/**
 * An entry's model as its maker names it (owner review of 2026-12-20: `/admin/models` showed
 * "platform/claude-opus / platform/claude-opus / runs anthropic/tranibor-claude-opus via anthropic", two
 * aliases and a wire protocol, never the model): "Claude Opus 5.5", the rule of the agent pages (OR-1204-03).
 */
export function modelName(entry: ModelCatalogueEntry): string {
  return modelLabelParts(entryModel(entry)).name;
}

/** Who makes the model an entry runs ("Anthropic", "OpenAI"); `null` when the gateway never said. */
export function vendorOf(entry: ModelCatalogueEntry): string | null {
  return providerMark(entryModel(entry).vendor)?.label ?? null;
}

/**
 * The name the gateway routes an entry to, when it is not the provider's model itself: with a gateway in
 * front of another (`platform/claude-opus` → `tranibor-claude-opus` at the inference gateway → `claude-opus-5-5`)
 * it is the other gateway's alias. Without the wire prefix (`anthropic/`), which names a protocol, not a maker.
 */
export function upstreamName(entry: ModelCatalogueEntry): string | null {
  const row = entryModel(entry);
  const bare = (id: string) => id.slice(id.lastIndexOf("/") + 1);
  if (!row.upstream) return null;
  if (row.providerModel && bare(row.providerModel) === bare(row.upstream)) return null;
  return bare(row.upstream);
}

/** What serves an entry: the provider it names, else the organisation's gateway, and the name it is called there. */
export function ServedBy({ entry }: { entry: ModelCatalogueEntry }) {
  const { t } = useMessages();
  const upstream = upstreamName(entry);
  return (
    <span className="block text-xs" data-testid={`served-${entry.model_name}`}>
      <span className="block" data-verbatim={entry.provider_name ? true : undefined}>
        {servedBy(t, entry)}
      </span>
      {upstream && (
        <span className="block break-words text-ink-muted">
          {t("partsB.modelCatalogue.calledUpstream")}{" "}
          <span className="font-mono" data-verbatim>
            {upstream}
          </span>
        </span>
      )}
    </span>
  );
}

/** What the gateway says of an entry's model: its context window and capabilities. */
export function ModelFacts({ entry }: { entry: ModelCatalogueEntry }) {
  const { t } = useMessages();
  if (!entry.gateway) return null;
  return (
    <span className="mt-1 flex flex-wrap gap-1">
      {entry.gateway.max_input_tokens != null && (
        <Badge tone="neutral">{contextWindow(entry.gateway.max_input_tokens, t)}</Badge>
      )}
      {entry.gateway.supports_tool_calling && (
        <Badge tone="neutral">{t("partsB.modelCatalogue.tools")}</Badge>
      )}
      {entry.gateway.supports_vision && (
        <Badge tone="neutral">{t("partsB.modelCatalogue.vision")}</Badge>
      )}
    </span>
  );
}

/** Who may use an entry, as the list says it: everyone, the projects it is granted to, or nobody. */
function EnabledFor({ entry }: { entry: ModelCatalogueEntry }) {
  const { t } = useMessages();
  const reach = reachOf(entry);
  const projects = entry.granted_projects ?? [];
  return (
    <span className="block text-xs" data-testid={`reach-${entry.model_name}`}>
      <Badge tone={reach === "nobody" ? "neutral" : "ok"} variant="soft">
        {reach === "some"
          ? t(
              projects.length === 1
                ? "partsB.modelCatalogue.grant.countOne"
                : "partsB.modelCatalogue.grant.countMany",
              { n: projects.length },
            )
          : t(`partsB.modelCatalogue.grant.${reach}`)}
      </Badge>
      {reach === "some" && (
        <span className="mt-1 block break-words text-ink-muted" data-verbatim>
          {projects.join(", ")}
        </span>
      )}
    </span>
  );
}

/** When the gateway last listed an entry, or since when it no longer does. */
export function SeenState({ entry }: { entry: ModelCatalogueEntry }) {
  const { t } = useMessages();
  return entry.missing_since ? (
    <Badge tone="warn" title={t("partsB.modelCatalogue.goneTitle")}>
      {t("partsB.modelCatalogue.goneSince", {
        when: when(t, entry.missing_since),
      })}
    </Badge>
  ) : (
    <span className="text-xs text-ink-muted">
      {entry.source === "manual" ? "—" : when(t, entry.last_seen_at)}
    </span>
  );
}

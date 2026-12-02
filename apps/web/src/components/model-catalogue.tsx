// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Confirmation } from "@/components/confirmed-gesture";
import {
  Alert,
  Badge,
  Button,
  Card,
  ErrorNote,
  ReadState,
  Input,
  Select,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { ProviderLogo } from "@/components/provider-logo";
import { api } from "@/lib/api";
import { translate, useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { useSession } from "@/lib/session";
import type {
  ModelCatalogue,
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

const when = (t: Translate, iso?: string | null) =>
  iso ? new Date(iso).toLocaleDateString() : t("partsB.modelCatalogue.never");
const price = (t: Translate, entry: ModelCatalogueEntry) =>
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
  // The providers declared for this organisation, to name the one that serves a model (ADR 0258 §5).
  const providers = useQuery({
    queryKey: ["providers", org],
    queryFn: () => api.orgProviders(org),
    select: (page) => page.items.map((p) => p.name),
    retry: false,
  });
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
  /** What `platform/<tier>` runs, read from the catalogue entry of that alias. */
  const aliasTarget = (tier: string) =>
    data.entries.find((e) => e.model_name === `platform/${tier}`)?.gateway
      ?.upstream_model;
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
                <Link href="/admin/connectors">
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
                  <Link href="/admin/connectors">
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
              <Link href="/admin/connectors?type=gateway/litellm#declare">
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
                          <span className="font-mono">{aliasTarget(tier)}</span>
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
            <Button
              tone="accent"
              onClick={() =>
                void act(async () => {
                  const r = await api.syncModelCatalogue(org);
                  setMessage(
                    t("partsB.modelCatalogue.synced", {
                      added: r.added,
                      missing: r.missing,
                      seen: r.seen,
                    }),
                  );
                })
              }
            >
              {t("partsB.modelCatalogue.sync")}
            </Button>
          )
        }
      >
        <div className="space-y-4">
          {data.entries.length === 0 ? (
            <p className="text-sm text-ink-muted" data-testid="no-models">
              {t("partsB.modelCatalogue.noModels")}{" "}
              {canEdit
                ? t("partsB.modelCatalogue.noModelsAdmin")
                : t("partsB.modelCatalogue.noModelsMember")}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <Table data-testid="model-entries">
                <THead>
                  <TR>
                    <TH>{t("partsB.modelCatalogue.col.enabled")}</TH>
                    <TH>{t("partsB.modelCatalogue.col.model")}</TH>
                    <TH>{t("partsB.modelCatalogue.col.price")}</TH>
                    <TH>{t("partsB.modelCatalogue.col.roles")}</TH>
                    <TH>{t("partsB.modelCatalogue.col.usages")}</TH>
                    <TH>{t("partsB.modelCatalogue.col.seen")}</TH>
                    <TH>
                      <span className="sr-only">
                        {t("partsB.modelCatalogue.col.actions")}
                      </span>
                    </TH>
                  </TR>
                </THead>
                <TBody>
                  {data.entries.map((entry) => (
                    <EntryRow
                      key={entry.id}
                      entry={entry}
                      canEdit={canEdit}
                      org={org}
                      act={act}
                      providers={providers.data ?? []}
                    />
                  ))}
                </TBody>
              </Table>
            </div>
          )}
          {canEdit && <AddModel org={org} act={act} />}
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

function EntryRow({
  entry,
  canEdit,
  org,
  act,
  providers,
}: {
  entry: ModelCatalogue["entries"][number];
  canEdit: boolean;
  org: string;
  providers: string[];
  act: (gesture: () => Promise<unknown>, done?: string) => Promise<void>;
}) {
  const { t } = useMessages();
  const [input, setInput] = useState(
    entry.price_override?.input_per_1k?.toString() ?? "",
  );
  const [output, setOutput] = useState(
    entry.price_override?.output_per_1k?.toString() ?? "",
  );
  const patch = (
    body: Parameters<typeof api.updateModelCatalogueEntry>[2],
    done: string,
  ) => act(() => api.updateModelCatalogueEntry(org, entry.id, body), done);
  const roles = entry.allowed_roles ?? [];
  return (
    <TR data-testid={`model-${entry.model_name}`}>
      <TD>
        <input
          type="checkbox"
          aria-label={t("partsB.modelCatalogue.enable", {
            model: entry.model_name,
          })}
          checked={entry.enabled}
          disabled={!canEdit}
          onChange={(e) =>
            void patch(
              { enabled: e.target.checked },
              t(
                e.target.checked
                  ? "partsB.modelCatalogue.enabled"
                  : "partsB.modelCatalogue.disabled",
                { model: entry.model_name },
              ),
            )
          }
        />
      </TD>
      <TD>
        <span className="flex items-center gap-2">
          <ProviderLogo provider={entry.gateway?.provider} size="sm" />
          <span className="font-medium">
            {entry.display_name || entry.model_name}
          </span>
        </span>
        <span className="block font-mono text-xs text-ink-muted">
          {entry.model_name}
        </span>
        {entry.gateway?.upstream_model ? (
          <span
            className="block break-words text-xs"
            data-testid={`upstream-${entry.model_name}`}
          >
            {t("partsB.modelCatalogue.runs")}{" "}
            <span className="font-mono">{entry.gateway.upstream_model}</span>
            {entry.gateway.provider
              ? ` ${t("partsB.modelCatalogue.via", { provider: entry.gateway.provider })}`
              : ""}
          </span>
        ) : (
          entry.gateway?.provider && (
            <span className="block text-xs text-ink-muted">
              {t("partsB.modelCatalogue.via", {
                provider: entry.gateway.provider,
              })}
            </span>
          )
        )}
        {entry.gateway && (
          <span className="mt-1 flex flex-wrap gap-1">
            {entry.gateway.max_input_tokens != null && (
              <Badge tone="neutral">
                {contextWindow(entry.gateway.max_input_tokens, t)}
              </Badge>
            )}
            {entry.gateway.supports_tool_calling && (
              <Badge tone="neutral">{t("partsB.modelCatalogue.tools")}</Badge>
            )}
            {entry.gateway.supports_vision && (
              <Badge tone="neutral">{t("partsB.modelCatalogue.vision")}</Badge>
            )}
          </span>
        )}
        {entry.source === "manual" && (
          <Badge tone="neutral">{t("partsB.modelCatalogue.byHand")}</Badge>
        )}
        {canEdit || entry.provider_name ? (
          <label className="mt-1 flex items-center gap-1 text-xs text-ink-muted">
            {t("partsB.modelCatalogue.provider")}
            <select
              aria-label={t("partsB.modelCatalogue.providerOf", {
                model: entry.model_name,
              })}
              className="rounded border border-line-strong bg-surface px-1 py-0.5 text-xs text-ink"
              value={entry.provider_name ?? ""}
              disabled={!canEdit}
              onChange={(e) =>
                void patch(
                  e.target.value
                    ? { provider_name: e.target.value }
                    : { clear_provider_name: true },
                  e.target.value
                    ? t("partsB.modelCatalogue.nowRunsThrough", {
                        model: entry.model_name,
                        provider: e.target.value,
                      })
                    : t("partsB.modelCatalogue.backOnGateway", {
                        model: entry.model_name,
                      }),
                )
              }
            >
              <option value="">{t("partsB.modelCatalogue.orgGateway")}</option>
              {[
                ...new Set([
                  ...providers,
                  ...(entry.provider_name ? [entry.provider_name] : []),
                ]),
              ].map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </TD>
      <TD>
        <span className="text-xs text-ink-muted">{price(t, entry)}</span>
        {canEdit && (
          <span className="mt-1 flex items-center gap-1">
            <Input
              aria-label={t("partsB.modelCatalogue.inputPrice", {
                model: entry.model_name,
              })}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={t("partsB.modelCatalogue.in")}
              className="w-16 min-w-0"
            />
            <Input
              aria-label={t("partsB.modelCatalogue.outputPrice", {
                model: entry.model_name,
              })}
              value={output}
              onChange={(e) => setOutput(e.target.value)}
              placeholder={t("partsB.modelCatalogue.out")}
              className="w-16 min-w-0"
            />
            <Button
              size="sm"
              disabled={
                input === "" ||
                output === "" ||
                Number.isNaN(Number(input)) ||
                Number.isNaN(Number(output))
              }
              onClick={() =>
                void patch(
                  {
                    price_override: {
                      input_per_1k: Number(input),
                      output_per_1k: Number(output),
                    },
                  },
                  t("partsB.modelCatalogue.priceSaved"),
                )
              }
            >
              {t("partsB.modelCatalogue.override")}
            </Button>
            {entry.price_override && (
              <Button
                size="sm"
                onClick={() =>
                  void patch(
                    { clear_price_override: true },
                    t("partsB.modelCatalogue.overrideRemoved"),
                  )
                }
              >
                {t("partsB.modelCatalogue.clear")}
              </Button>
            )}
          </span>
        )}
      </TD>
      <TD>
        <details>
          <summary className="cursor-pointer text-xs">
            {roles.length
              ? roles.join(", ")
              : t("partsB.modelCatalogue.allRoles")}
          </summary>
          <div className="mt-1 flex flex-col gap-1">
            {STAGE_ROLES.map((role) => (
              <label key={role} className="flex items-center gap-1 text-xs">
                <input
                  type="checkbox"
                  aria-label={t("partsB.modelCatalogue.roleFor", {
                    role,
                    model: entry.model_name,
                  })}
                  checked={roles.includes(role)}
                  disabled={!canEdit}
                  onChange={(e) =>
                    void patch(
                      {
                        allowed_roles: e.target.checked
                          ? [...roles, role]
                          : roles.filter((r) => r !== role),
                      },
                      t("partsB.modelCatalogue.rolesSaved"),
                    )
                  }
                />
                {role}
              </label>
            ))}
          </div>
        </details>
      </TD>
      <TD>
        <span className="flex flex-col gap-1">
          {USAGES.map((usage) => (
            <label key={usage} className="flex items-center gap-1 text-xs">
              <input
                type="checkbox"
                aria-label={t("partsB.modelCatalogue.usageOf", {
                  usage,
                  model: entry.model_name,
                })}
                checked={(entry.usages ?? []).includes(usage)}
                disabled={!canEdit}
                onChange={(e) =>
                  void patch(
                    {
                      usages: e.target.checked
                        ? [...(entry.usages ?? []), usage]
                        : (entry.usages ?? []).filter((u) => u !== usage),
                    },
                    t("partsB.modelCatalogue.usagesSaved"),
                  )
                }
              />
              {usage}
            </label>
          ))}
        </span>
      </TD>
      <TD>
        {entry.missing_since ? (
          <Badge tone="warn" title={t("partsB.modelCatalogue.goneTitle")}>
            {t("partsB.modelCatalogue.goneSince", {
              when: when(t, entry.missing_since),
            })}
          </Badge>
        ) : (
          <span className="text-xs text-ink-muted">
            {entry.source === "manual" ? "—" : when(t, entry.last_seen_at)}
          </span>
        )}
      </TD>
      <TD>
        {canEdit && entry.source === "manual" && (
          <Button
            size="sm"
            tone="danger"
            onClick={() =>
              void act(
                () => api.deleteModelCatalogueEntry(org, entry.id),
                t("partsB.modelCatalogue.removed", { model: entry.model_name }),
              )
            }
          >
            {t("partsB.modelCatalogue.remove")}
          </Button>
        )}
      </TD>
    </TR>
  );
}

function AddModel({
  org,
  act,
}: {
  org: string;
  act: (gesture: () => Promise<unknown>, done?: string) => Promise<void>;
}) {
  const { t } = useMessages();
  const [name, setName] = useState("");
  return (
    <form
      className="flex flex-wrap items-end gap-2 text-sm"
      aria-label={t("partsB.modelCatalogue.addManually")}
      onSubmit={(event) => {
        event.preventDefault();
        void act(
          () => api.addModelCatalogueEntry(org, { model_name: name.trim() }),
          t("partsB.modelCatalogue.added", { model: name.trim() }),
        ).then(() => setName(""));
      }}
    >
      <label className="flex min-w-0 flex-col gap-1">
        <span className="text-xs text-ink-muted">
          {t("partsB.modelCatalogue.addLabel")}
        </span>
        <Input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="provider/model-name"
          className="w-64 min-w-0 font-mono"
        />
      </label>
      <Button type="submit" disabled={!name.trim()}>
        {t("partsB.modelCatalogue.addManually")}
      </Button>
    </form>
  );
}

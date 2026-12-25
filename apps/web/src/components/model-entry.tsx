// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  ModelFacts,
  SeenState,
  STAGE_ROLES,
  USAGES,
  modelEntryHref,
  price,
  upstreamName,
  vendorOf,
} from "@/components/model-catalogue";
import { ModelLabel } from "@/components/model-label";
import { DataAndSecurity, MayBeUsedFor, TagsEditor, WhatItIs } from "@/components/models/entry-facts";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  Field,
  Input,
  ReadState,
  Select,
} from "@/components/ui";
import { useLiveProjects } from "@/lib/all-projects";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { entryModel } from "@/lib/model-resolution";
import { useSession } from "@/lib/session";
import type { ModelCatalogueEntry } from "@/lib/types";

const MODELS_HREF = "/admin/models";

/** An organisation administrator of the session's organisation: who changes the catalogue. */
function useCanEditModels(): boolean {
  const { org, orgs } = useSession();
  return (orgs ?? []).find((o) => o.slug === org)?.role === "org_admin";
}

/** One fact of an entry's page: its label, then its value or its editor. */
function Row({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <>
      <dt className="pt-1 text-xs text-ink-muted">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}

/**
 * One model of the catalogue (OR-1204A, ADR 0265): what the gateway says it runs, and — for an organisation
 * administrator — whether it is enabled, which provider serves it, its price override, the stage roles and
 * usages it is limited to, and its removal when it was added by hand. The catalogue's list opens it.
 */
export function ModelEntryPanel({ id }: { id: string }) {
  const { org } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  const canEdit = useCanEditModels();
  const catalogue = useQuery({
    queryKey: ["model-catalogue", org],
    queryFn: () => api.modelCatalogue(org),
    retry: false,
  });
  // The providers declared for this organisation, to name the one that serves a model (ADR 0258 §5).
  const providers = useQuery({
    queryKey: ["providers", org],
    queryFn: () => api.orgProviders(org),
    select: (page) => page.items.map((p) => p.name),
    retry: false,
  });
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (catalogue.error || !catalogue.data)
    return (
      <ReadState
        lecture={catalogue}
        quoi={t("partsB.modelCatalogue.readWhat")}
      />
    );
  const entry = catalogue.data.entries.find((e) => e.id === id);
  if (!entry)
    return (
      <Empty title={t("partsB.modelEntry.notFoundTitle")}>
        {t("partsB.modelEntry.notFound")}{" "}
        <Link href={MODELS_HREF}>{t("partsB.modelEntry.back")}</Link>
      </Empty>
    );

  async function act(gesture: () => Promise<unknown>, done: string) {
    setError(null);
    setMessage(null);
    try {
      await gesture();
      setMessage(done);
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

  return (
    <div className="space-y-4">
      <p className="text-sm">
        <Link href={MODELS_HREF}>{t("partsB.modelEntry.back")}</Link>
      </p>
      <Card
        title={entry.display_name || entry.model_name}
        verbatimTitle
        action={
          canEdit &&
          entry.source === "manual" && (
            <ConfirmedGesture
              tonDuBouton="danger"
              question={t("partsB.modelCatalogue.removeQuestion", {
                models: entry.model_name,
              })}
              confirmer={t("partsB.modelCatalogue.remove")}
              action={async () => {
                await api.deleteModelCatalogueEntry(org, entry.id);
                await client.invalidateQueries({
                  queryKey: ["model-catalogue", org],
                });
                router.push(MODELS_HREF);
              }}
            >
              {t("partsB.modelCatalogue.remove")}
            </ConfirmedGesture>
          )
        }
      >
        <div className="space-y-4 text-sm" data-testid={`model-entry-${entry.model_name}`}>
          <div>
            <p className="flex flex-wrap items-center gap-2">
              <ModelLabel row={entryModel(entry)} />
              {entry.source === "manual" && (
                <Badge tone="neutral">{t("partsB.modelCatalogue.byHand")}</Badge>
              )}
            </p>
            <ModelFacts entry={entry} />
          </div>
          <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-6 gap-y-3">
            <Row label={t("partsB.modelCatalogue.col.vendor")}>
              <span data-testid="entry-vendor">{vendorOf(entry) ?? "—"}</span>
            </Row>
            <Row label={t("partsB.modelCatalogue.col.seen")}>
              <SeenState entry={entry} />
            </Row>
            <Row label={t("partsB.modelCatalogue.grant.column")}>
              <label className="flex items-center gap-2 text-xs">
                <input
                  type="checkbox"
                  aria-label={t("partsB.modelCatalogue.enable", {
                    model: entry.model_name,
                  })}
                  checked={entry.enabled}
                  disabled={!canEdit}
                  onChange={(e) =>
                    void act(
                      () =>
                        api.updateModelCatalogueEntry(org, entry.id, {
                          enabled: e.target.checked,
                        }),
                      t(
                        e.target.checked
                          ? "partsB.modelCatalogue.enabled"
                          : "partsB.modelCatalogue.disabled",
                        { model: entry.model_name },
                      ),
                    )
                  }
                />
                {t(
                  entry.enabled
                    ? "partsB.modelCatalogue.grant.everyone"
                    : "partsB.modelCatalogue.grant.notEveryone",
                )}
              </label>
              {!entry.enabled && (
                <GrantedProjects entry={entry} canEdit={canEdit} act={act} org={org} />
              )}
            </Row>
            <Row label={t("partsB.modelCatalogue.col.servedBy")}>
              <ProviderChoice
                entry={entry}
                canEdit={canEdit}
                providers={providers.data ?? []}
                act={act}
                org={org}
              />
              {upstreamName(entry) && (
                <span className="mt-1 block text-xs text-ink-muted" data-testid="entry-upstream">
                  {t("partsB.modelCatalogue.calledUpstream")}{" "}
                  <span className="font-mono" data-verbatim>
                    {upstreamName(entry)}
                  </span>
                </span>
              )}
            </Row>
            <Row label={t("partsB.modelCatalogue.col.price")}>
              <PriceEditor entry={entry} canEdit={canEdit} act={act} org={org} />
            </Row>
            <Row label={t("partsB.modelCatalogue.col.roles")}>
              <Choices
                entry={entry}
                canEdit={canEdit}
                act={act}
                org={org}
                values={STAGE_ROLES}
                chosen={entry.allowed_roles ?? []}
                field="allowed_roles"
                label={(role) =>
                  t("partsB.modelCatalogue.roleFor", {
                    role,
                    model: entry.model_name,
                  })
                }
                done={t("partsB.modelCatalogue.rolesSaved")}
                note={
                  (entry.allowed_roles ?? []).length === 0
                    ? t("partsB.modelCatalogue.allRoles")
                    : null
                }
              />
            </Row>
            <Row label={t("partsB.modelCatalogue.col.usages")}>
              <Choices
                entry={entry}
                canEdit={canEdit}
                act={act}
                org={org}
                values={USAGES}
                chosen={entry.usages ?? []}
                field="usages"
                label={(usage) =>
                  t("partsB.modelCatalogue.usageOf", {
                    usage,
                    model: entry.model_name,
                  })
                }
                done={t("partsB.modelCatalogue.usagesSaved")}
                note={null}
              />
            </Row>
          </dl>
          <WhatItIs entry={entry} />
          <DataAndSecurity entry={entry} canEdit={canEdit} org={org} />
          <TagsEditor entry={entry} canEdit={canEdit} org={org} />
          <MayBeUsedFor entry={entry} />
          {message && (
            <p role="status" className="text-sm text-ink-muted">
              {message}
            </p>
          )}
          {error && <ErrorNote>{error}</ErrorNote>}
        </div>
      </Card>
    </div>
  );
}

type Act = (gesture: () => Promise<unknown>, done: string) => Promise<void>;

function ProviderChoice({
  entry,
  canEdit,
  providers,
  act,
  org,
}: {
  entry: ModelCatalogueEntry;
  canEdit: boolean;
  providers: string[];
  act: Act;
  org: string;
}) {
  const { t } = useMessages();
  return (
    <Select
      aria-label={t("partsB.modelCatalogue.providerOf", {
        model: entry.model_name,
      })}
      className="w-64 min-w-0"
      value={entry.provider_name ?? ""}
      disabled={!canEdit}
      onChange={(e) =>
        void act(
          () =>
            api.updateModelCatalogueEntry(
              org,
              entry.id,
              e.target.value
                ? { provider_name: e.target.value }
                : { clear_provider_name: true },
            ),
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
    </Select>
  );
}

function PriceEditor({
  entry,
  canEdit,
  act,
  org,
}: {
  entry: ModelCatalogueEntry;
  canEdit: boolean;
  act: Act;
  org: string;
}) {
  const { t } = useMessages();
  const [input, setInput] = useState(
    entry.price_override?.input_per_1k?.toString() ?? "",
  );
  const [output, setOutput] = useState(
    entry.price_override?.output_per_1k?.toString() ?? "",
  );
  return (
    <div className="space-y-1">
      <span className="text-xs text-ink-muted">{price(t, entry)}</span>
      {canEdit && (
        <span className="flex flex-wrap items-center gap-1">
          <Input
            aria-label={t("partsB.modelCatalogue.inputPrice", {
              model: entry.model_name,
            })}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={t("partsB.modelCatalogue.in")}
            className="w-20 min-w-0"
          />
          <Input
            aria-label={t("partsB.modelCatalogue.outputPrice", {
              model: entry.model_name,
            })}
            value={output}
            onChange={(e) => setOutput(e.target.value)}
            placeholder={t("partsB.modelCatalogue.out")}
            className="w-20 min-w-0"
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
              void act(
                () =>
                  api.updateModelCatalogueEntry(org, entry.id, {
                    price_override: {
                      input_per_1k: Number(input),
                      output_per_1k: Number(output),
                    },
                  }),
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
                void act(
                  () =>
                    api.updateModelCatalogueEntry(org, entry.id, {
                      clear_price_override: true,
                    }),
                  t("partsB.modelCatalogue.overrideRemoved"),
                )
              }
            >
              {t("partsB.modelCatalogue.clear")}
            </Button>
          )}
        </span>
      )}
    </div>
  );
}

/**
 * The projects a model that is not enabled for everyone is granted to (ADR 0384), saved at each tick. The
 * whole list is sent, so the ticks wait for the save in hand: a second one would drop the first.
 */
function GrantedProjects({
  entry,
  canEdit,
  act,
  org,
}: {
  entry: ModelCatalogueEntry;
  canEdit: boolean;
  act: Act;
  org: string;
}) {
  const { t } = useMessages();
  const projects = useLiveProjects(org, canEdit);
  const [busy, setBusy] = useState(false);
  const granted = entry.granted_projects ?? [];
  const offered = (projects.data ?? []).map((p) => p.slug);
  // A grant whose project is not offered (archived) stays listed, so that it can be taken back.
  const slugs = [...new Set([...offered, ...granted])].sort();
  async function save(next: string[]) {
    setBusy(true);
    await act(
      () => api.updateModelCatalogueEntry(org, entry.id, { granted_projects: next }),
      t("partsB.modelCatalogue.grant.saved", { model: entry.model_name }),
    );
    setBusy(false);
  }
  return (
    <div className="mt-2 space-y-1" data-testid="entry-grants">
      <p className="text-xs text-ink-muted">
        {t(
          granted.length
            ? "partsB.modelCatalogue.grant.onlyThese"
            : "partsB.modelCatalogue.grant.noProject",
        )}
      </p>
      {projects.error && <ErrorNote>{String(projects.error)}</ErrorNote>}
      <div className="flex max-h-48 flex-wrap gap-x-4 gap-y-1 overflow-y-auto">
        {(canEdit ? slugs : granted).map((slug) => (
          <label key={slug} className="flex items-center gap-1 text-xs">
            <input
              type="checkbox"
              aria-label={t("partsB.modelCatalogue.grant.to", {
                model: entry.model_name,
                project: slug,
              })}
              checked={granted.includes(slug)}
              disabled={!canEdit || busy}
              onChange={(e) =>
                void save(
                  e.target.checked
                    ? [...granted, slug]
                    : granted.filter((s) => s !== slug),
                )
              }
            />
            <span data-verbatim>{slug}</span>
          </label>
        ))}
      </div>
    </div>
  );
}

/** The stage roles or the usages an entry is limited to: one checkbox each, written at each change. */
function Choices({
  entry,
  canEdit,
  act,
  org,
  values,
  chosen,
  field,
  label,
  done,
  note,
}: {
  entry: ModelCatalogueEntry;
  canEdit: boolean;
  act: Act;
  org: string;
  values: readonly string[];
  chosen: string[];
  field: "allowed_roles" | "usages";
  label: (value: string) => string;
  done: string;
  note: string | null;
}) {
  return (
    <div className="space-y-1">
      {note && <p className="text-xs text-ink-muted">{note}</p>}
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {values.map((value) => (
          <label key={value} className="flex items-center gap-1 text-xs">
            <input
              type="checkbox"
              aria-label={label(value)}
              checked={chosen.includes(value)}
              disabled={!canEdit}
              onChange={(e) =>
                void act(
                  () =>
                    api.updateModelCatalogueEntry(org, entry.id, {
                      [field]: e.target.checked
                        ? [...chosen, value]
                        : chosen.filter((v) => v !== value),
                    }),
                  done,
                )
              }
            />
            {value}
          </label>
        ))}
      </div>
    </div>
  );
}

/**
 * Add a model by hand (OR-1204A, ADR 0265 §4): the creation page of the catalogue's list, for a model the
 * gateway routes but does not list. Once added, its page opens, where its roles, usages and price are set.
 */
export function NewModelPanel() {
  const { org } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  const canEdit = useCanEditModels();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!canEdit)
    return <ErrorNote>{t("partsB.modelEntry.newForbidden")}</ErrorNote>;

  async function add() {
    setBusy(true);
    setError(null);
    try {
      const created = await api.addModelCatalogueEntry(org, {
        model_name: name.trim(),
      });
      await client.invalidateQueries({ queryKey: ["model-catalogue", org] });
      router.push(created?.id ? modelEntryHref(created.id) : MODELS_HREF);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("partsB.modelCatalogue.refused"),
      );
      setBusy(false);
    }
  }

  return (
    <Card title={t("partsB.modelEntry.newTitle")}>
      <form
        className="space-y-3"
        aria-label={t("partsB.modelCatalogue.addManually")}
        onSubmit={(event) => {
          event.preventDefault();
          if (name.trim() && !busy) void add();
        }}
      >
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("partsB.modelEntry.newIntro")}
        </p>
        <Field label={t("partsB.modelCatalogue.addLabel")}>
          {(props) => (
            <Input
              {...props}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="provider/model-name"
              autoComplete="off"
              className="w-80 min-w-0 font-mono"
            />
          )}
        </Field>
        <Button tone="primary" type="submit" disabled={!name.trim() || busy}>
          {t("partsB.modelCatalogue.addManually")}
        </Button>
        {error && <ErrorNote>{error}</ErrorNote>}
        <p className="text-sm">
          <Link href={MODELS_HREF}>{t("partsB.modelEntry.back")}</Link>
        </p>
      </form>
    </Card>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { contextWindow, vendorOf } from "@/components/model-catalogue";
import { DataHandlingFacts } from "@/components/models/data-handling-facts";
import { Modalities, UsableFor } from "@/components/models/model-badges";
import { Badge, Button, ErrorNote, Field, Input, Select } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { modalitiesOf, modelHref } from "@/lib/library-models";
import {
  fieldErrors,
  formOf,
  NO_ATTESTATION,
  overrideOf,
  retentionIsValid,
  withTag,
  factSource,
  type AttestationForm,
} from "@/lib/model-facts";
import type { ModelCatalogueEntry } from "@/lib/types";

const Cell = ({ label, children }: { label: ReactNode; children: ReactNode }) => (
  <>
    <dt className="pt-0.5 text-xs text-ink-muted">{label}</dt>
    <dd className="min-w-0">{children}</dd>
  </>
);

/** What the provider says a model is: read only, every fact it did not state said so in words. */
export function WhatItIs({ entry }: { entry: ModelCatalogueEntry }) {
  const { t } = useMessages();
  const gateway = entry.gateway;
  const notStated = <span className="text-ink-muted">{t("partsB.libraryModels.notStated")}</span>;
  return (
    <section className="space-y-2" aria-label={t("partsB.modelEntry.whatItIs")} data-testid="what-it-is">
      <h3 className="text-sm font-semibold">{t("partsB.modelEntry.whatItIs")}</h3>
      {gateway?.expires_at && (
        <p className="text-xs text-warn" data-testid="entry-expires">
          {t("partsB.modelEntry.withdrawn", { date: new Date(gateway.expires_at).toLocaleDateString() })}
        </p>
      )}
      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-6 gap-y-2">
        <Cell label={t("partsB.modelCatalogue.col.vendor")}>
          <span data-testid="what-vendor">{vendorOf(entry) ?? gateway?.vendor ?? notStated}</span>
        </Cell>
        <Cell label={t("partsB.modelEntry.description")}>
          <span data-verbatim={gateway?.description ? true : undefined} data-testid="what-description">
            {gateway?.description || notStated}
          </span>
        </Cell>
        <Cell label={t("partsB.modelEntry.modalities")}>
          <span className="flex flex-col gap-1 text-xs" data-testid="what-modalities">
            <Modalities label={t("partsB.libraryModels.reads")} kinds={modalitiesOf(gateway?.input_modalities)} />
            <Modalities label={t("partsB.libraryModels.writes")} kinds={modalitiesOf(gateway?.output_modalities)} />
          </span>
        </Cell>
        <Cell label={t("partsB.libraryModels.col.context")}>
          <span data-testid="what-context">
            {gateway?.max_input_tokens ? contextWindow(gateway.max_input_tokens, t) : notStated}
          </span>
        </Cell>
        <Cell label={t("partsB.modelEntry.maxOutput")}>
          <span data-testid="what-max-output">
            {gateway?.max_output_tokens ? contextWindow(gateway.max_output_tokens, t) : notStated}
          </span>
        </Cell>
      </dl>
    </section>
  );
}

/** The sentence of a refusal: the API's own, whatever the shape of its answer. */
function sentenceOf(cause: unknown, fallback: string): string {
  return cause instanceof Error && cause.message ? cause.message : fallback;
}

/**
 * What a model does with the data it receives, with who says so, and where an administrator attests what the
 * provider declares (ADR 0350 §6): the provider declares, an administrator attests, and attesting replaces it
 * field by field. A field left empty keeps the provider's declaration.
 */
export function DataAndSecurity({ entry, canEdit, org }: { entry: ModelCatalogueEntry; canEdit: boolean; org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const override = entry.data_handling_override;
  const attested = Object.values(override ?? {}).some((v) => v !== null && v !== undefined);
  const effective = entry.data_handling ?? { ...(entry.gateway?.data_handling ?? {}), ...(attested ? override : {}) };
  const [form, setForm] = useState<AttestationForm>(() => formOf(override));
  const [errors, setErrors] = useState<Partial<Record<keyof AttestationForm, string>>>({});
  const [general, setGeneral] = useState<string[]>([]);
  const [status, setStatus] = useState<string | null>(null);
  const body = overrideOf(form);
  const hasAttestation = Object.keys(body).length > 0;
  const set = (patch: Partial<AttestationForm>) => {
    setForm((current) => ({ ...current, ...patch }));
    setErrors((current) => Object.fromEntries(Object.entries(current).filter(([name]) => !(name in patch))));
  };
  const refresh = async () => {
    await client.invalidateQueries({ queryKey: ["model-catalogue", org] });
    await client.invalidateQueries({ queryKey: ["usable-models", org] });
  };

  async function save() {
    setErrors({});
    setGeneral([]);
    setStatus(null);
    if (!retentionIsValid(form.retention)) {
      setErrors({ retention: t("partsB.modelEntry.attest.retentionInvalid") });
      return;
    }
    try {
      await api.updateModelCatalogueEntry(org, entry.id, { data_handling_override: body });
      setStatus(t("partsB.modelEntry.attest.saved"));
      await refresh();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 422) {
        const mapped = fieldErrors(cause.problem.errors);
        setErrors(mapped.fields);
        const none = Object.keys(mapped.fields).length === 0;
        setGeneral(mapped.general.length ? mapped.general : none ? [cause.message] : []);
      } else setGeneral([sentenceOf(cause, t("partsB.modelCatalogue.refused"))]);
    }
  }

  return (
    <section className="space-y-3" aria-label={t("partsB.modelEntry.dataSecurity")} data-testid="data-security">
      <h3 className="text-sm font-semibold">{t("partsB.modelEntry.dataSecurity")}</h3>
      <DataHandlingFacts facts={effective} sourceOf={(fact) => factSource(entry, fact)} />
      {canEdit && (
        <form
          className="space-y-3 rounded-md border border-line p-3"
          aria-label={t("partsB.modelEntry.attest.title")}
          data-testid="attestation-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (hasAttestation) void save();
          }}
        >
          <p className="text-xs text-ink-muted">{t("partsB.modelEntry.attest.intro")}</p>
          <div className="grid gap-3 sm:grid-cols-2 [&>*]:min-w-0">
            <Field label={t("partsB.modelEntry.attest.retention")} hint={t("partsB.modelEntry.attest.retentionHint")} error={errors.retention}>
              {(props) => (
                <Input {...props} inputMode="numeric" value={form.retention} onChange={(e) => set({ retention: e.target.value })} />
              )}
            </Field>
            <Field label={t("partsB.modelEntry.attest.training")} error={errors.training}>
              {(props) => (
                <Select {...props} value={form.training} onChange={(e) => set({ training: e.target.value as AttestationForm["training"] })}>
                  <option value="">{t("partsB.modelEntry.attest.notAttested")}</option>
                  <option value="yes">{t("partsB.modelEntry.attest.trainingYes")}</option>
                  <option value="no">{t("partsB.modelEntry.attest.trainingNo")}</option>
                </Select>
              )}
            </Field>
            <Field label={t("partsB.modelEntry.attest.hosting")} error={errors.hosting}>
              {(props) => (
                <Select {...props} value={form.hosting} onChange={(e) => set({ hosting: e.target.value as AttestationForm["hosting"] })}>
                  <option value="">{t("partsB.modelEntry.attest.notAttested")}</option>
                  <option value="on_premise">{t("partsB.modelEntry.attest.hostingOnPremise")}</option>
                  <option value="vendor">{t("partsB.modelEntry.attest.hostingVendor")}</option>
                  <option value="aggregator">{t("partsB.modelEntry.attest.hostingAggregator")}</option>
                </Select>
              )}
            </Field>
            <Field label={t("partsB.modelEntry.attest.assurance")} error={errors.assurance}>
              {(props) => (
                <Select {...props} value={form.assurance} onChange={(e) => set({ assurance: e.target.value as AttestationForm["assurance"] })}>
                  <option value="">{t("partsB.modelEntry.attest.notAttested")}</option>
                  <option value="contract">{t("partsB.modelEntry.attest.assuranceContract")}</option>
                  <option value="declared">{t("partsB.modelEntry.attest.assuranceDeclared")}</option>
                </Select>
              )}
            </Field>
            <Field label={t("partsB.modelEntry.attest.region")} error={errors.region}>
              {(props) => <Input {...props} value={form.region} onChange={(e) => set({ region: e.target.value })} autoComplete="off" />}
            </Field>
            <Field label={t("partsB.modelEntry.attest.terms")} error={errors.terms}>
              {(props) => <Input {...props} value={form.terms} onChange={(e) => set({ terms: e.target.value })} autoComplete="off" />}
            </Field>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button tone="primary" type="submit" disabled={!hasAttestation}>
              {t("partsB.modelEntry.attest.save")}
            </Button>
            {attested && (
              <ConfirmedGesture
                question={t("partsB.modelEntry.attest.removeQuestion", { model: entry.model_name })}
                confirmer={t("partsB.modelEntry.attest.remove")}
                action={async () => {
                  setGeneral([]);
                  setStatus(null);
                  try {
                    await api.updateModelCatalogueEntry(org, entry.id, { clear_data_handling_override: true });
                  } catch (cause) {
                    setGeneral([sentenceOf(cause, t("partsB.modelCatalogue.refused"))]);
                    throw cause;
                  }
                  setForm(NO_ATTESTATION);
                  setStatus(t("partsB.modelEntry.attest.removed"));
                  await refresh();
                }}
              >
                {t("partsB.modelEntry.attest.remove")}
              </ConfirmedGesture>
            )}
          </div>
          {status && (
            <p role="status" className="text-xs text-ink-muted">
              {status}
            </p>
          )}
          {general.map((line) => (
            <ErrorNote key={line}>{line}</ErrorNote>
          ))}
        </form>
      )}
    </section>
  );
}

/** The tags of an entry, which a data policy may name (ADR 0351): chips written at each change. */
export function TagsEditor({ entry, canEdit, org }: { entry: ModelCatalogueEntry; canEdit: boolean; org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const tags = entry.tags ?? [];
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function write(next: string[]): Promise<boolean> {
    setError(null);
    try {
      await api.updateModelCatalogueEntry(org, entry.id, { tags: next });
    } catch (cause) {
      const mapped = cause instanceof ApiError && cause.status === 422 ? fieldErrors(cause.problem.errors) : null;
      setError(mapped?.fields.tags ?? sentenceOf(cause, t("partsB.modelCatalogue.refused")));
      return false;
    }
    await client.invalidateQueries({ queryKey: ["model-catalogue", org] });
    await client.invalidateQueries({ queryKey: ["usable-models", org] });
    return true;
  }

  return (
    <section className="space-y-2" aria-label={t("partsB.modelEntry.tags")} data-testid="entry-tags">
      <h3 className="text-sm font-semibold">{t("partsB.modelEntry.tags")}</h3>
      <p className="text-xs text-ink-muted">{t("partsB.modelEntry.tagsHint")}</p>
      <p className="flex flex-wrap items-center gap-1">
        {tags.length === 0 && <span className="text-xs text-ink-muted">{t("partsB.modelEntry.noTags")}</span>}
        {tags.map((tag) => (
          <Badge key={tag} tone="neutral">
            <span data-verbatim>{tag}</span>
            {canEdit && (
              <button
                type="button"
                className="ml-1"
                aria-label={t("partsB.modelEntry.removeTag", { tag })}
                onClick={() => void write(tags.filter((x) => x !== tag))}
              >
                ×
              </button>
            )}
          </Badge>
        ))}
      </p>
      {canEdit && (
        <form
          className="flex flex-wrap items-start gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            const next = withTag(tags, draft);
            if (next) void write(next).then((ok) => ok && setDraft(""));
          }}
        >
          <Field label={t("partsB.modelEntry.addTag")} error={error}>
            {(props) => (
              <Input {...props} value={draft} onChange={(e) => setDraft(e.target.value)} autoComplete="off" className="w-48 min-w-0" />
            )}
          </Field>
          <Button type="submit" size="sm" disabled={draft.trim() === ""}>
            {t("partsB.modelEntry.addTagButton")}
          </Button>
        </form>
      )}
    </section>
  );
}

/** The data classes the organisation's policy admits the model for, read only, with its Library page. */
export function MayBeUsedFor({ entry }: { entry: ModelCatalogueEntry }) {
  const { t } = useMessages();
  return (
    <section className="space-y-2" aria-label={t("partsB.libraryModels.col.usableFor")} data-testid="may-be-used-for">
      <h3 className="text-sm font-semibold">{t("partsB.libraryModels.col.usableFor")}</h3>
      <UsableFor classes={entry.allowed_classes} />
      <p className="text-xs">
        <Link href={modelHref(entry.model_name)}>{t("partsB.modelEntry.inLibrary")}</Link>
      </p>
    </section>
  );
}

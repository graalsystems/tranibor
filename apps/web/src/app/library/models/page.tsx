// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import { contextWindow, servedBy } from "@/components/model-catalogue";
import { ModelLabel } from "@/components/model-label";
import { OrgPageHeader } from "@/components/org-page-header";
import { Badge, Empty, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { usd } from "@/lib/format";
import type { Translate } from "@/lib/next-step";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  DATA_CLASSES,
  MODALITIES,
  filtersOf,
  matchesFilters,
  modalitiesOf,
  modelHref,
  modelsListHref,
  priceOf,
  priceRank,
  searchTextOf,
  usableModelRow,
  vendorLabel,
  type ModelFilters,
} from "@/lib/library-models";
import { useSession } from "@/lib/session";
import type { UsableModel } from "@/lib/types";

/**
 * Library → Models (S106-16, ADR 0265, ADR 0351): the models a member may give an agent, one row each, with
 * what they cost per million tokens, what they read and write, and the data they may be used for. Members
 * only read: no tick, no Create. A row opens the model's own page (S106-17). Every fact the API did not send
 * is said in words ("Not stated", "Not assessed yet"), never an empty cell that would read as "no".
 */
export default function ModelsPage() {
  const { t } = useMessages();
  return (
    <Suspense fallback={<Empty>{t("partsB.libraryModels.reading")}</Empty>}>
      <Models />
    </Suspense>
  );
}

const CLASS_LABEL: Record<(typeof DATA_CLASSES)[number], MessageKey> = {
  public: "partsB.libraryModels.class.public",
  internal: "partsB.libraryModels.class.internal",
  secret: "partsB.libraryModels.class.secret",
};

const MODALITY_LABEL: Record<(typeof MODALITIES)[number], MessageKey> = {
  text: "partsB.libraryModels.modality.text",
  image: "partsB.libraryModels.modality.image",
  audio: "partsB.libraryModels.modality.audio",
  video: "partsB.libraryModels.modality.video",
  file: "partsB.libraryModels.modality.file",
};

/** A modality in words; one the console has no word for is shown as the gateway states it. */
function modalityWord(t: Translate, kind: string): string {
  const key = MODALITY_LABEL[kind as keyof typeof MODALITY_LABEL];
  return key ? t(key) : kind;
}

function Modalities({ label, kinds }: { label: string; kinds: string[] | null }) {
  const { t } = useMessages();
  return (
    <span className="flex flex-wrap items-center gap-1">
      <span className="text-ink-muted">{label}</span>
      {kinds ? (
        kinds.map((kind) => (
          <Badge key={kind} tone="neutral">
            {modalityWord(t, kind)}
          </Badge>
        ))
      ) : (
        <span className="text-ink-muted">{t("partsB.libraryModels.notStated")}</span>
      )}
    </span>
  );
}

function Price({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  const price = priceOf(model);
  if (price.kind === "free") return <Badge tone="ok">{t("partsB.libraryModels.free")}</Badge>;
  if (price.kind === "none") return <span className="text-ink-muted">{t("partsB.libraryModels.noPrice")}</span>;
  const said = (value: number | null) => (value == null ? t("partsB.libraryModels.notStated") : usd(value));
  return (
    <span className="flex flex-col">
      <span>{t("partsB.libraryModels.priceIn", { price: said(price.input) })}</span>
      <span>{t("partsB.libraryModels.priceOut", { price: said(price.output) })}</span>
    </span>
  );
}

function UsableFor({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  const classes = model.allowed_classes;
  if (!classes) return <span className="text-ink-muted">{t("partsB.libraryModels.notAssessed")}</span>;
  const held = DATA_CLASSES.filter((c) => classes.includes(c));
  if (held.length === 0) return <span className="text-ink-muted">{t("partsB.libraryModels.noClass")}</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {held.map((c) => (
        <Badge key={c} tone="ok">
          {t(CLASS_LABEL[c])}
        </Badge>
      ))}
    </span>
  );
}

function Models() {
  const { t } = useMessages();
  const { org } = useSession();
  const router = useRouter();
  const query = useSearchParams();
  const filters = filtersOf(query);
  // No usage is asked: the route's default is `agent`, the models a member may give an agent.
  const models = useQuery({
    queryKey: ["usable-models", org, "library"],
    queryFn: () => api.usableModels(org),
  });
  const all = models.data ?? [];
  const rows = all.filter((m) => matchesFilters(m, filters));
  const vendors = [...new Set(all.flatMap((m) => vendorLabel(m) ?? []))].sort((a, b) => a.localeCompare(b));
  const readable = [...new Set(all.flatMap((m) => modalitiesOf(m.input_modalities) ?? []))];

  function show(next: Partial<ModelFilters>) {
    router.replace(modelsListHref({ ...filters, ...next }), { scroll: false });
  }

  const columns: DataColumn<UsableModel>[] = [
    {
      key: "model",
      header: t("partsB.libraryModels.col.model"),
      cell: (m) => (
        <span className="flex flex-col gap-0.5">
          <ModelLabel row={usableModelRow(m)} />
          {m.description && (
            <span className="max-w-md text-xs font-normal text-ink-muted" data-verbatim>
              {m.description}
            </span>
          )}
        </span>
      ),
      sortValue: (m) => m.display_name || m.model_name,
    },
    {
      key: "vendor",
      header: t("partsB.libraryModels.col.vendor"),
      className: "text-xs",
      cell: (m) => {
        const vendor = vendorLabel(m);
        return vendor ? (
          <span data-verbatim>{vendor}</span>
        ) : (
          <span className="text-ink-muted">{t("partsB.libraryModels.notStated")}</span>
        );
      },
      sortValue: (m) => vendorLabel(m),
    },
    {
      key: "servedBy",
      header: t("partsB.libraryModels.col.servedBy"),
      className: "text-xs",
      cell: (m) => (
        <span data-verbatim={m.provider_name ? true : undefined}>{servedBy(t, m)}</span>
      ),
      sortValue: (m) => servedBy(t, m),
    },
    {
      key: "price",
      header: t("partsB.libraryModels.col.price"),
      className: "text-xs",
      cell: (m) => <Price model={m} />,
      sortValue: priceRank,
    },
    {
      key: "reads",
      header: t("partsB.libraryModels.col.reads"),
      className: "text-xs",
      cell: (m) => (
        <span className="flex flex-col gap-1">
          <Modalities label={t("partsB.libraryModels.reads")} kinds={modalitiesOf(m.input_modalities)} />
          <Modalities label={t("partsB.libraryModels.writes")} kinds={modalitiesOf(m.output_modalities)} />
        </span>
      ),
    },
    {
      key: "context",
      header: t("partsB.libraryModels.col.context"),
      className: "text-xs",
      cell: (m) =>
        m.max_input_tokens ? (
          contextWindow(m.max_input_tokens, t)
        ) : (
          <span className="text-ink-muted">{t("partsB.libraryModels.notStated")}</span>
        ),
      sortValue: (m) => m.max_input_tokens,
    },
    {
      key: "usableFor",
      header: t("partsB.libraryModels.col.usableFor"),
      className: "text-xs",
      cell: (m) => <UsableFor model={m} />,
      sortValue: (m) => (m.allowed_classes ? m.allowed_classes.length : null),
    },
  ];

  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("partsB.libraryModels.title")}
        eyebrow={t("partsB.libraryModels.eyebrow")}
        description={t("partsB.libraryModels.intro")}
      />
      {models.error ? (
        <ErrorNote>{models.error instanceof Error ? models.error.message : String(models.error)}</ErrorNote>
      ) : !models.data ? (
        <p className="text-sm text-ink-muted">{t("partsB.libraryModels.reading")}</p>
      ) : (
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(m) => m.model_name}
          searchText={searchTextOf}
          searchPlaceholder={t("partsB.libraryModels.search")}
          rowHref={(m) => modelHref(m.model_name)}
          caption={t("partsB.libraryModels.title")}
          testId="library-models"
          rowTestId={(m) => `model-${m.model_name}`}
          initialSort={{ key: "model", direction: "asc" }}
          toolbar={
            <div className="flex flex-wrap gap-2">
              <Select
                aria-label={t("partsB.libraryModels.filter.vendor")}
                value={filters.vendor}
                onChange={(event) => show({ vendor: event.target.value })}
              >
                <option value="">{t("partsB.libraryModels.filter.vendorAll")}</option>
                {vendors.map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </Select>
              <Select
                aria-label={t("partsB.libraryModels.filter.reads")}
                value={filters.reads}
                onChange={(event) => show({ reads: event.target.value })}
              >
                <option value="">{t("partsB.libraryModels.filter.readsAll")}</option>
                {readable.map((kind) => (
                  <option key={kind} value={kind}>
                    {modalityWord(t, kind)}
                  </option>
                ))}
              </Select>
              <Select
                aria-label={t("partsB.libraryModels.filter.price")}
                value={filters.price}
                onChange={(event) => show({ price: event.target.value as ModelFilters["price"] })}
              >
                <option value="">{t("partsB.libraryModels.filter.priceAll")}</option>
                <option value="free">{t("partsB.libraryModels.filter.free")}</option>
                <option value="paid">{t("partsB.libraryModels.filter.paid")}</option>
              </Select>
              <Select
                aria-label={t("partsB.libraryModels.filter.class")}
                value={filters.dataClass}
                onChange={(event) => show({ dataClass: event.target.value as ModelFilters["dataClass"] })}
              >
                <option value="">{t("partsB.libraryModels.filter.classAll")}</option>
                {DATA_CLASSES.map((c) => (
                  <option key={c} value={c}>
                    {t(CLASS_LABEL[c])}
                  </option>
                ))}
              </Select>
            </div>
          }
          empty={
            all.length === 0 ? (
              <>
                <strong className="block">{t("partsB.libraryModels.emptyTitle")}</strong>
                {t("partsB.libraryModels.empty")}
              </>
            ) : (
              t("partsB.libraryModels.noMatch")
            )
          }
        />
      )}
    </div>
  );
}

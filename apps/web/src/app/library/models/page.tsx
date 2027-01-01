// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import { MyRequests, ProjectPicker, STATE_LABEL, StateCell, useLibraryModels } from "@/components/library-model-requests";
import { contextWindow, servedBy } from "@/components/model-catalogue";
import { ModelLabel } from "@/components/model-label";
import { Modalities, UsableFor } from "@/components/models/model-badges";
import { OrgPageHeader } from "@/components/org-page-header";
import { Badge, Empty, ErrorNote, Select } from "@/components/ui";
import { usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import {
  DATA_CLASSES,
  filtersOf,
  matchesFilters,
  MODEL_STATES,
  modalitiesOf,
  modelHref,
  modelsListHref,
  priceOf,
  priceRank,
  realModelName,
  searchTextOf,
  stateOf,
  usableModelRow,
  vendorLabel,
  type ModelFilters,
} from "@/lib/library-models";
import { CLASS_LABEL, modalityWord, usageWord } from "@/lib/library-model-words";
import { useDataPolicyMode } from "@/lib/data-policy";
import { useSession } from "@/lib/session";
import type { UsableModel } from "@/lib/types";

/**
 * Library → Models (S106-16, ADR 0265, ADR 0351): the models a member may give an agent, one row each, with
 * what they cost per million tokens, what they read and write, and the data they may be used for. Members
 * only read: no tick, no Create. A row opens the model's own page (S106-17). Every fact the API did not send
 * is said in words ("Not stated", "Not assessed yet"), never an empty cell that would read as "no".
 *
 * Seeing is not using (S106-44, ADR 0384): the whole catalogue is read with each model's state for the project
 * chosen, only the usable ones shown until another state is asked for, and the person's own requests below.
 */
export default function ModelsPage() {
  const { t } = useMessages();
  return (
    <Suspense fallback={<Empty>{t("partsB.libraryModels.reading")}</Empty>}>
      <Models />
    </Suspense>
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

function Models() {
  const { t } = useMessages();
  const { org } = useSession();
  const router = useRouter();
  const query = useSearchParams();
  // A policy that is `off` restricts nothing: no data-class column, no filter on it, and a `?class=` left in an
  // old address is ignored (S106-26).
  const restricted = useDataPolicyMode(org) !== "off";
  const filters = { ...filtersOf(query), ...(restricted ? {} : { dataClass: "" as const }) };
  // Every usage is asked, each model saying what it is enabled for (agents, embeddings, …).
  const models = useLibraryModels(org, filters.project);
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
      sortValue: realModelName,
    },
    {
      key: "state",
      header: t("partsB.libraryModelRequests.col.state"),
      className: "text-xs",
      cell: (m) => <StateCell model={m} />,
      sortValue: (m) => MODEL_STATES.indexOf(stateOf(m)),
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
      key: "usedFor",
      header: t("partsB.libraryModels.col.usedFor"),
      className: "text-xs",
      cell: (m) =>
        (m.usages ?? []).length > 0 ? (
          <span className="flex flex-wrap gap-1" data-testid="usages-of">
            {(m.usages ?? []).map((u) => (
              <Badge key={u} tone="neutral">
                {usageWord(t, u)}
              </Badge>
            ))}
          </span>
        ) : (
          <span className="text-ink-muted">{t("partsB.libraryModels.notStated")}</span>
        ),
      sortValue: (m) => (m.usages ?? []).join(", "),
    },
    ...(restricted
      ? [
          {
            key: "usableFor",
            header: t("partsB.libraryModels.col.usableFor"),
            className: "text-xs",
            cell: (m: UsableModel) => <UsableFor classes={m.allowed_classes} />,
            sortValue: (m: UsableModel) => (m.allowed_classes ? m.allowed_classes.length : null),
          },
        ]
      : []),
  ];

  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("partsB.libraryModels.title")}
        eyebrow={t("partsB.libraryModels.eyebrow")}
        description={t("partsB.libraryModels.intro")}
      />
      <div className="flex flex-wrap items-center gap-2">
        <ProjectPicker value={filters.project} onChange={(project) => show({ project })} />
        <Select
          className="w-56 max-w-full"
          aria-label={t("partsB.libraryModelRequests.filter.state")}
          value={filters.state}
          onChange={(event) => show({ state: event.target.value as ModelFilters["state"] })}
        >
          {MODEL_STATES.map((s) => (
            <option key={s} value={s}>
              {t(STATE_LABEL[s])}
            </option>
          ))}
          <option value="all">{t("partsB.libraryModelRequests.filter.stateAll")}</option>
        </Select>
      </div>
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
          rowHref={(m) => modelHref(m.model_name, filters.project)}
          caption={t("partsB.libraryModels.title")}
          testId="library-models"
          rowTestId={(m) => `model-${m.model_name}`}
          initialSort={{ key: "model", direction: "asc" }}
          toolbar={
            <div className="grid w-full gap-2 sm:grid-cols-2 lg:grid-cols-4">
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
              {restricted && (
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
              )}
            </div>
          }
          empty={
            all.length === 0 ? (
              <>
                <strong className="block">{t("partsB.libraryModels.emptyTitle")}</strong>
                {t("partsB.libraryModels.empty")}
              </>
            ) : filters.state === "usable" && !all.some((m) => stateOf(m) === "usable") ? (
              t("partsB.libraryModelRequests.noneUsable")
            ) : (
              t("partsB.libraryModels.noMatch")
            )
          }
        />
      )}
      <MyRequests />
    </div>
  );
}

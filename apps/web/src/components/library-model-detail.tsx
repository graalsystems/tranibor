// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";
import { contextWindow, servedBy } from "@/components/model-catalogue";
import { ModelLabel } from "@/components/model-label";
import { OrgPageHeader } from "@/components/org-page-header";
import { Badge, Card, Empty, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { usd } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  DATA_CLASSES,
  isWebAddress,
  modalitiesOf,
  modelNameOf,
  modelsListHref,
  priceOf,
  usableModelRow,
  vendorLabel,
} from "@/lib/library-models";
import { CLASS_LABEL, modalityWord } from "@/lib/library-model-words";
import { useDataPolicyMode } from "@/lib/data-policy";
import { useSession } from "@/lib/session";
import type { ModelDataHandling, UsableModel } from "@/lib/types";

const D = "partsB.libraryModels.detail.";
const key = (name: string) => `${D}${name}` as MessageKey;
const BACK = "/library/models";

/** One fact: its label, then its value (or "Not stated" in words, never an empty cell). */
export function Fact({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <>
      <dt className="pt-0.5 text-xs text-ink-muted">{label}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </>
  );
}

/** The facts of a section, as a definition list. */
export function Facts({ children, testId }: { children: ReactNode; testId?: string }) {
  return (
    <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-6 gap-y-2" data-testid={testId}>
      {children}
    </dl>
  );
}

function Unknown({ words }: { words: string }) {
  return <span className="text-ink-muted">{words}</span>;
}

/**
 * One model of the Library (S106-17, ADR 0350, ADR 0351): what it costs, who makes and serves it, what it can do,
 * what is known of how it handles data and who says so, and the data classes it may be used for. A fact has three
 * states, a value, an explicit "no", and "not stated" said in words: an unknown never reads as a no.
 */
export function ModelDetail({ segments }: { segments: readonly string[] }) {
  const { t } = useMessages();
  const { org } = useSession();
  const name = modelNameOf(segments);
  // The same read as the list: there is no route for one model, and an unknown one is simply not in it.
  const models = useQuery({
    queryKey: ["usable-models", org, "library", "any"],
    queryFn: () => api.usableModels(org, { usage: "any" }),
  });
  const restricted = useDataPolicyMode(org) !== "off";
  const model = (models.data ?? []).find((m) => m.model_name === name);
  const back = (
    <p className="text-sm">
      <Link href={BACK}>{t(key("back"))}</Link>
    </p>
  );

  if (models.error)
    return (
      <div className="space-y-4">
        {back}
        <ErrorNote>{models.error instanceof Error ? models.error.message : String(models.error)}</ErrorNote>
      </div>
    );
  if (!models.data)
    return (
      <div className="space-y-4">
        {back}
        <p className="text-sm text-ink-muted">{t(key("reading"))}</p>
      </div>
    );
  if (!model)
    return (
      <div className="space-y-4">
        {back}
        <Empty title={t(key("notFoundTitle"))}>
          {t(key("notFound"))} <Link href={BACK}>{t(key("back"))}</Link>
        </Empty>
      </div>
    );

  return (
    <div className="space-y-6">
      {back}
      <OrgPageHeader
        title={<ModelLabel row={usableModelRow(model)} />}
        eyebrow={t("partsB.libraryModels.eyebrow")}
        description={model.description ? <span data-verbatim>{model.description}</span> : undefined}
      />
      {(model.tags ?? []).length > 0 && (
        <ul aria-label={t(key("tags"))} className="flex flex-wrap gap-1" data-testid="model-tags">
          {(model.tags ?? []).map((tag) => (
            <li key={tag} data-verbatim>
              <Badge tone="neutral">
                <span data-verbatim>{tag}</span>
              </Badge>
            </li>
          ))}
        </ul>
      )}
      <PriceCard model={model} />
      <ProviderCard model={model} />
      <AbilitiesCard model={model} />
      <DataCard handling={model.data_handling} />
      {restricted ? (
        <UseCard model={model} />
      ) : (
        // A policy that is `off` restricts nothing: the classes are the administrator's to read, not a limit here.
        <p className="text-sm text-ink-muted" data-testid="use-unrestricted">
          {t(key("use.unrestricted"))}
        </p>
      )}
    </div>
  );
}

export function PriceCard({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  const price = priceOf(model);
  const said = (value: number | null) => (value == null ? <Unknown words={t("partsB.libraryModels.notStated")} /> : usd(value));
  return (
    <Card title={t(key("section.price"))} data-testid="section-price">
      {price.kind === "free" ? (
        <div className="space-y-1 text-sm">
          <Badge tone="ok">{t("partsB.libraryModels.free")}</Badge>
          <p>{t(key("price.freeNote"))}</p>
        </div>
      ) : price.kind === "none" ? (
        <div className="space-y-1 text-sm">
          <p className="text-ink-muted">{t("partsB.libraryModels.noPrice")}</p>
          <p>{t(key("price.noneNote"))}</p>
        </div>
      ) : (
        <Facts>
          <Fact label={t(key("price.input"))}>{said(price.input)}</Fact>
          <Fact label={t(key("price.output"))}>{said(price.output)}</Fact>
        </Facts>
      )}
    </Card>
  );
}

export function ProviderCard({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  const vendor = vendorLabel(model);
  const named = model.provider_name ?? null;
  // The gateway of the deployment serves a model at its maker's or through its own route; a named provider that
  // is not the maker is an intermediary.
  const intermediary = named != null && (vendor == null || named.trim().toLowerCase() !== vendor.toLowerCase());
  return (
    <Card title={t(key("section.provider"))} data-testid="section-provider">
      <div className="space-y-2">
        <Facts>
          <Fact label={t(key("provider.vendor"))}>
            {vendor ? <span data-verbatim>{vendor}</span> : <Unknown words={t("partsB.libraryModels.notStated")} />}
          </Fact>
          <Fact label={t(key("provider.servedBy"))}>
            <span data-verbatim={named ? true : undefined}>{servedBy(t, model)}</span>
          </Fact>
        </Facts>
        {intermediary && <p className="text-sm">{t(key("provider.intermediary"))}</p>}
      </div>
    </Card>
  );
}

export function AbilitiesCard({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  const notStated = <Unknown words={t("partsB.libraryModels.notStated")} />;
  const kinds = (list: string[] | undefined) => {
    const found = modalitiesOf(list);
    return found ? (
      <span className="flex flex-wrap gap-1">
        {found.map((kind) => (
          <Badge key={kind} tone="neutral">
            {modalityWord(t, kind)}
          </Badge>
        ))}
      </span>
    ) : (
      notStated
    );
  };
  const tokens = (n: number | null | undefined) => (n ? contextWindow(n, t) : notStated);
  const flag = (value: boolean | null | undefined) =>
    value == null ? notStated : value ? t(key("yes")) : t(key("no"));
  return (
    <Card title={t(key("section.can"))} data-testid="section-can">
      <Facts>
        <Fact label={t(key("can.reads"))}>{kinds(model.input_modalities)}</Fact>
        <Fact label={t(key("can.writes"))}>{kinds(model.output_modalities)}</Fact>
        <Fact label={t(key("can.context"))}>{tokens(model.max_input_tokens)}</Fact>
        <Fact label={t(key("can.maxOutput"))}>{tokens(model.max_output_tokens)}</Fact>
        <Fact label={t(key("can.tools"))}>{flag(model.supports_tool_calling)}</Fact>
        <Fact label={t(key("can.vision"))}>{flag(model.supports_vision)}</Fact>
        <Fact label={t(key("can.reasoning"))}>{flag(model.supports_reasoning)}</Fact>
      </Facts>
    </Card>
  );
}

const HOSTING: Record<NonNullable<ModelDataHandling["hosting"]>, string> = {
  on_premise: "data.hostingOnPremise",
  vendor: "data.hostingVendor",
  aggregator: "data.hostingAggregator",
};
const ASSURANCE: Record<"contract" | "declared", string> = {
  contract: "data.assuranceContract",
  declared: "data.assuranceDeclared",
};

export function DataCard({ handling }: { handling: ModelDataHandling | null | undefined }) {
  const { t } = useMessages();
  const unknown = <Unknown words={t(key("notStatedByProvider"))} />;
  if (!handling)
    return (
      <Card title={t(key("section.data"))} data-testid="section-data">
        <p className="text-sm text-ink-muted">{t(key("data.noneKnown"))}</p>
      </Card>
    );
  const days = handling.retention_days;
  const retention =
    days == null
      ? unknown
      : days <= 0
        ? t(key("data.retentionNone"))
        : days === 1
          ? t(key("data.retentionOne"))
          : t(key("data.retentionDays"), { n: days });
  const training =
    handling.training_use == null ? unknown : t(key(handling.training_use ? "data.trainingYes" : "data.trainingNo"));
  const hosting = handling.hosting ? t(key(HOSTING[handling.hosting])) : unknown;
  const region = handling.region ? t(key("data.regionIn"), { region: handling.region }) : unknown;
  const assurance = t(key(handling.assurance ? ASSURANCE[handling.assurance] : "data.assuranceNone"));
  const ref = handling.terms_ref?.trim();
  const terms = !ref ? (
    unknown
  ) : isWebAddress(ref) ? (
    <a href={ref} target="_blank" rel="noreferrer noopener" data-verbatim>
      {ref}
    </a>
  ) : (
    <span data-verbatim>{ref}</span>
  );
  return (
    <Card title={t(key("section.data"))} data-testid="section-data">
      <Facts>
        <Fact label={t(key("data.retention"))}>{retention}</Fact>
        <Fact label={t(key("data.training"))}>{training}</Fact>
        <Fact label={t(key("data.hosting"))}>{hosting}</Fact>
        <Fact label={t(key("data.region"))}>{region}</Fact>
        <Fact label={t(key("data.assurance"))}>{assurance}</Fact>
        <Fact label={t(key("data.terms"))}>{terms}</Fact>
      </Facts>
    </Card>
  );
}

export function UseCard({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  const classes = model.allowed_classes;
  return (
    <Card title={t(key("section.use"))} data-testid="section-use">
      <div className="space-y-3">
        <p className="text-sm text-ink-muted">{t(key("use.explain"))}</p>
        <ul className="space-y-2">
          {DATA_CLASSES.map((c) => {
            const label = t(CLASS_LABEL[c]);
            const noun = label.toLowerCase();
            return (
              <li key={c} className="text-sm" data-testid={`use-${c}`}>
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{label}</span>
                  {!classes ? (
                    <Badge tone="neutral">{t("partsB.libraryModels.notAssessed")}</Badge>
                  ) : classes.includes(c) ? (
                    <Badge tone="ok">{t(key("yes"))}</Badge>
                  ) : (
                    <Badge tone="warn">{t(key("no"))}</Badge>
                  )}
                  <Link href={modelsListHref({ dataClass: c })} className="text-xs">
                    {t(key("use.others"), { class: noun })}
                  </Link>
                </span>
                <span className="block text-xs text-ink-muted">
                  {!classes
                    ? t(key("use.unassessed"))
                    : classes.includes(c)
                      ? t(key("use.yes"))
                      : t(key("use.no"), { class: noun })}
                </span>
              </li>
            );
          })}
        </ul>
      </div>
    </Card>
  );
}

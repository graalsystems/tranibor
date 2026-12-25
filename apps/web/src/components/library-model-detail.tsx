// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  ArrowRight,
  BadgeCheck,
  Brain,
  Check,
  Clock,
  Coins,
  Eye,
  FileText,
  Maximize2,
  Server,
  Sparkles,
  TriangleAlert,
  Wrench,
  X,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import type { ReactNode } from "react";
import { CopyButton } from "@/components/ask/message-actions";
import { contextWindow, servedBy } from "@/components/model-catalogue";
import { modelLabelParts } from "@/components/model-label";
import { ProjectPicker, StateBand, useLibraryModels } from "@/components/library-model-requests";
import { factValue } from "@/components/models/data-handling-facts";
import { OrgPageHeader } from "@/components/org-page-header";
import { ProviderLogo } from "@/components/provider-logo";
import { Badge, Card, Empty, ErrorNote } from "@/components/ui";
import { cn } from "@/lib/cn";
import { useDataPolicyMode } from "@/lib/data-policy";
import { usd } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { CLASS_LABEL, modalityWord } from "@/lib/library-model-words";
import {
  DATA_CLASSES,
  modalitiesOf,
  modelHref,
  modelNameOf,
  modelsListHref,
  perMillion,
  priceOf,
  usableModelRow,
  vendorLabel,
} from "@/lib/library-models";
import { useSession } from "@/lib/session";
import type { DataClass, UsableModel } from "@/lib/types";

const key = (name: string) => `partsB.libraryModels.detail.${name}` as MessageKey;
/**
 * One model of the Library (S106-17, redrawn by S106-30; ADR 0350, ADR 0351): the model it really is, the data it
 * may see, its figures, what is known of how it handles data and who says so, then what it can do. An unknown never
 * reads as a no, and a figure the API does not give has no tile. Above it, its state for the project chosen and
 * what the person may do about it (S106-44, ADR 0384).
 */
export function ModelDetail({ segments }: { segments: readonly string[] }) {
  const { t } = useMessages();
  const { org } = useSession();
  const name = modelNameOf(segments);
  const router = useRouter();
  const project = useSearchParams().get("project") ?? "";
  const BACK = modelsListHref({ project });
  // The same read as the list: there is no route for one model, and an unknown one is simply not in it.
  const models = useLibraryModels(org, project);
  const restricted = useDataPolicyMode(org) !== "off";
  const model = (models.data ?? []).find((m) => m.model_name === name);
  const back = (
    <p className="text-sm">
      <Link href={BACK}>{t(key("back"))}</Link>
    </p>
  );

  if (models.error || !models.data || !model)
    return (
      <div className="space-y-4">
        {back}
        {models.error ? (
          <ErrorNote>{models.error instanceof Error ? models.error.message : String(models.error)}</ErrorNote>
        ) : !models.data ? (
          <p className="text-sm text-ink-muted">{t(key("reading"))}</p>
        ) : (
          <Empty title={t(key("notFoundTitle"))}>
            {t(key("notFound"))} <Link href={BACK}>{t(key("back"))}</Link>
          </Empty>
        )}
      </div>
    );

  const row = usableModelRow(model);
  const { name: real, alias } = modelLabelParts(row);
  const vendor = vendorLabel(model);
  const tags = model.tags ?? [];

  return (
    <div className="space-y-6">
      {back}
      <div className="space-y-2">
        <OrgPageHeader
          title={<span data-verbatim>{real}</span>}
          eyebrow={
            vendor ? (
              <span className="inline-flex items-center gap-1.5" data-testid="model-maker">
                <ProviderLogo provider={row.vendor} size="sm" />
                <span data-verbatim>{vendor}</span>
              </span>
            ) : (
              t("partsB.libraryModels.eyebrow")
            )
          }
          description={model.description ? <span data-verbatim>{model.description}</span> : undefined}
        />
        <p className="flex flex-wrap items-center gap-2 text-sm" data-testid="model-use-name">
          <span className="text-ink-muted">{t(key("useName"))}</span>
          <code className="break-all font-mono" data-verbatim>
            {model.model_name}
          </code>
          <CopyButton text={model.model_name} label={t(key("copyName"), { name: model.model_name })} />
          {alias && (model.provider_model || model.upstream_model) && (
            <Badge tone="info">{t(key("isAlias"), { name: real })}</Badge>
          )}
        </p>
        {tags.length > 0 && (
          <ul aria-label={t(key("tags"))} className="flex flex-wrap gap-1" data-testid="model-tags">
            {tags.map((tag) => (
              <li key={tag} data-verbatim>
                <Badge tone="neutral">
                  <span>{tag}</span>
                </Badge>
              </li>
            ))}
          </ul>
        )}
      </div>
      <ProjectPicker
        value={project}
        onChange={(next) => router.replace(modelHref(model.model_name, next), { scroll: false })}
      />
      <StateBand model={model} project={project} />
      {restricted ? (
        <Verdict classes={model.allowed_classes} />
      ) : (
        // A policy that is `off` restricts nothing: the classes are the administrator's to read, not a limit here.
        <p className="text-sm text-ink-muted" data-testid="use-unrestricted">
          {t(key("use.unrestricted"))}
        </p>
      )}
      <Figures model={model} />
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-6">
          <DataCard model={model} />
          {restricted && <UseCard classes={model.allowed_classes} project={project} />}
          <Abilities model={model} />
        </div>
        <div className="min-w-0 space-y-6">
          <Origin model={model} vendor={vendor} />
          <PriceCard model={model} />
        </div>
      </div>
    </div>
  );
}

/** One sentence on the data the model may see, and one chip per class: an icon and a word, not colour alone. */
function Verdict({ classes }: { classes: readonly DataClass[] | undefined }) {
  const { t } = useMessages();
  const held = DATA_CLASSES.filter((c) => classes?.includes(c));
  const all = held.length === DATA_CLASSES.length;
  const sentence = !classes
    ? t(key("use.unassessed"))
    : all
      ? t(key("verdict.all"))
      : held.length === 0
        ? t(key("verdict.none"))
        : held.length === 1 && held[0] === "public"
          ? t(key("verdict.publicOnly"))
          : t(key("verdict.some"), { classes: held.map((c) => t(CLASS_LABEL[c])).join(", ") });
  return (
    <section
      className={cn(
        "space-y-2 rounded-md border p-4",
        all ? "border-succeeded-line bg-succeeded-soft" : "border-waiting-line bg-waiting-soft",
      )}
      data-testid="verdict"
    >
      <p className="font-medium">{sentence}</p>
      {classes && (
        <ul className="flex flex-wrap gap-2">
          {DATA_CLASSES.map((c) => {
            const yes = held.includes(c);
            const Icon = yes ? Check : X;
            return (
              <li key={c} data-testid={`verdict-${c}`}>
                <Badge tone={yes ? "ok" : "warn"} dot={false}>
                  <Icon size={12} aria-hidden />
                  {t(CLASS_LABEL[c])}: {t(key(yes ? "yes" : "no"))}
                </Badge>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/** A labelled value on its own tile; `warn` marks a value nobody states, with its own icon. */
function Tile({ icon, label, warn, children }: { icon: LucideIcon; label: string; warn?: boolean; children: ReactNode }) {
  const Icon = warn ? TriangleAlert : icon;
  return (
    <div
      className={cn("rounded-md border p-4", warn ? "border-waiting-line bg-waiting-soft" : "raised border-line")}
      data-warn={warn || undefined}
    >
      <dt className="flex items-center gap-2 text-xs text-ink-muted">
        <Icon size={15} aria-hidden />
        {label}
      </dt>
      <dd className="mt-1 text-sm">{children}</dd>
    </div>
  );
}

/** The figures the API gives, one tile each: none for what it does not give. */
function Figures({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  const price = priceOf(model);
  const reads = modalitiesOf(model.input_modalities);
  const writes = modalitiesOf(model.output_modalities);
  const words = (kinds: string[]) => kinds.map((kind) => modalityWord(t, kind)).join(", ");
  const priced = (label: "partsB.libraryModels.priceIn" | "partsB.libraryModels.priceOut", value: number | null) =>
    value != null && <span className="block">{t(label, { price: usd(value) })}</span>;
  return (
    <dl className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" data-testid="stats">
      {price.kind !== "none" && (
        <Tile icon={Coins} label={t("partsB.libraryModels.col.price")}>
          {price.kind === "free" ? (
            <>
              <strong className="block">{t("partsB.libraryModels.free")}</strong>
              <span className="text-xs text-ink-muted">{t(key("price.freeNote"))}</span>
            </>
          ) : (
            <>
              {priced("partsB.libraryModels.priceIn", price.input)}
              {priced("partsB.libraryModels.priceOut", price.output)}
            </>
          )}
        </Tile>
      )}
      {!!model.max_input_tokens && (
        <Tile icon={FileText} label={t(key("can.context"))}>
          {contextWindow(model.max_input_tokens, t)}
        </Tile>
      )}
      {!!model.max_output_tokens && (
        <Tile icon={Maximize2} label={t(key("can.maxOutput"))}>
          {contextWindow(model.max_output_tokens, t)}
        </Tile>
      )}
      {(reads || writes) && (
        <Tile icon={ArrowRight} label={t("partsB.libraryModels.col.reads")}>
          {reads && (
            <span className="block">
              {t("partsB.libraryModels.reads")}: {words(reads)}
            </span>
          )}
          {writes && (
            <span className="block">
              {t("partsB.libraryModels.writes")}: {words(writes)}
            </span>
          )}
        </Tile>
      )}
    </dl>
  );
}

/** How the model handles what it receives, one tile per fact, and the terms it rests on. */
function DataCard({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  const facts = model.data_handling;
  return (
    <Card title={t(key("section.data"))} data-testid="section-data">
      {!facts ? (
        <p className="flex items-center gap-2 text-sm text-waiting-ink" data-warn>
          <TriangleAlert size={15} aria-hidden />
          {t(key("data.noneKnown"))}
        </p>
      ) : (
        <div className="space-y-3">
          <dl className="grid gap-3 sm:grid-cols-2">
            <Tile icon={Clock} label={t(key("data.retention"))} warn={facts.retention_days == null}>
              {factValue(t, "retention_days", facts)}
            </Tile>
            <Tile icon={Sparkles} label={t(key("data.training"))} warn={facts.training_use == null}>
              {factValue(t, "training_use", facts)}
            </Tile>
            <Tile icon={Server} label={t(key("data.hosting"))} warn={!facts.hosting}>
              {factValue(t, "hosting", facts)}
              <dl className="mt-1 text-xs">
                <dt className="inline text-ink-muted">{t(key("data.region"))}</dt>{" "}
                <dd className={cn("inline", !facts.region && "text-waiting-ink")}>{factValue(t, "region", facts)}</dd>
              </dl>
            </Tile>
            <Tile icon={BadgeCheck} label={t(key("data.assurance"))} warn={!facts.assurance}>
              {factValue(t, "assurance", facts)}
            </Tile>
          </dl>
          <dl className="text-sm">
            <dt className="inline text-ink-muted">{t(key("data.terms"))}</dt>{" "}
            <dd className="inline break-all">{factValue(t, "terms_ref", facts)}</dd>
          </dl>
        </div>
      )}
    </Card>
  );
}

function UseCard({ classes, project }: { classes: readonly DataClass[] | undefined; project: string }) {
  const { t } = useMessages();
  return (
    <Card title={t(key("section.use"))} data-testid="section-use">
      <div className="space-y-3">
        <p className="text-sm text-ink-muted">{t(key("use.explain"))}</p>
        <ul className="divide-y divide-line">
          {DATA_CLASSES.map((c) => {
            const label = t(CLASS_LABEL[c]);
            const noun = label.toLowerCase();
            const yes = classes?.includes(c);
            return (
              <li key={c} className="py-2 text-sm" data-testid={`use-${c}`}>
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{label}</span>
                  <Badge tone={!classes ? "neutral" : yes ? "ok" : "warn"}>
                    {!classes ? t("partsB.libraryModels.notAssessed") : t(key(yes ? "yes" : "no"))}
                  </Badge>
                  <Link href={modelsListHref({ dataClass: c, project })} className="text-xs">
                    {t(key("use.others"), { class: noun })}
                  </Link>
                </span>
                <span className="block text-xs text-ink-muted">
                  {!classes ? t(key("use.unassessed")) : yes ? t(key("use.yes")) : t(key("use.no"), { class: noun })}
                </span>
              </li>
            );
          })}
        </ul>
      </div>
    </Card>
  );
}

const CAPABILITIES = [
  ["tools", Wrench, "supports_tool_calling"],
  ["vision", Eye, "supports_vision"],
  ["reasoning", Brain, "supports_reasoning"],
] as const;

/** A chip per capability: an absent or unstated one is dashed, muted and says which of the two it is. */
function Abilities({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  return (
    <Card title={t(key("section.can"))} data-testid="section-can">
      <ul className="flex flex-wrap gap-2">
        {CAPABILITIES.map(([capability, Icon, field]) => {
          const value = model[field];
          return (
            <li
              key={capability}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-pill border px-3 py-1 text-sm",
                value ? "border-line-strong" : "border-dashed border-line text-ink-muted",
              )}
              data-testid={`can-${capability}`}
              data-present={value === true}
            >
              <Icon size={14} aria-hidden />
              {t(key(`can.${capability}`))}
              {value ? (
                <span className="sr-only">: {t(key("yes"))}</span>
              ) : (
                <span className="text-xs">: {value == null ? t("partsB.libraryModels.notStated") : t(key("no"))}</span>
              )}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

/** The route of a request: the name an agent uses, what serves it, and the model behind, as far as it is said. */
function Origin({ model, vendor }: { model: UsableModel; vendor: string | null }) {
  const { t } = useMessages();
  const named = model.provider_name ?? null;
  // A named provider that is not the maker is an intermediary.
  const intermediary = named != null && (vendor == null || named.trim().toLowerCase() !== vendor.toLowerCase());
  const step = (label: string, value: ReactNode) => (
    <li>
      <span className="block text-xs text-ink-muted">{label}</span>
      {value}
    </li>
  );
  const mono = (value: string) => (
    <code className="break-all font-mono" data-verbatim>
      {value}
    </code>
  );
  return (
    <Card title={t(key("section.provider"))} data-testid="section-provider">
      <div className="space-y-3 text-sm">
        <ol className="space-y-2 border-l border-line pl-3" data-testid="route">
          {step(t(key("useName")), mono(model.model_name))}
          {step(t(key("provider.servedBy")), <span data-verbatim={named ? true : undefined}>{servedBy(t, model)}</span>)}
          {model.provider_model
            ? step(t(key("provider.model")), mono(model.provider_model))
            : model.upstream_model
              ? step(t(key("provider.upstream")), mono(model.upstream_model))
              : null}
        </ol>
        <p>
          <span className="text-ink-muted">{t(key("provider.vendor"))}</span>{" "}
          {vendor ? <span data-verbatim>{vendor}</span> : <span>{t("partsB.libraryModels.notStated")}</span>}
        </p>
        {intermediary && <p>{t(key("provider.intermediary"))}</p>}
      </div>
    </Card>
  );
}

function PriceCard({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  const price = priceOf(model);
  const cached = perMillion(model.cached_input_cost_per_1k);
  const line = (label: string, value: number | null) =>
    value != null && (
      <div className="flex justify-between gap-3">
        <dt className="text-ink-muted">{label}</dt>
        <dd>{usd(value)}</dd>
      </div>
    );
  return (
    <Card title={t(key("section.price"))} data-testid="section-price">
      {price.kind === "free" ? (
        <Badge tone="ok">{t("partsB.libraryModels.free")}</Badge>
      ) : price.kind === "none" ? (
        <div className="space-y-1 text-sm">
          <p className="text-ink-muted">{t("partsB.libraryModels.noPrice")}</p>
          <p>{t(key("price.noneNote"))}</p>
        </div>
      ) : (
        <dl className="space-y-1 text-sm">
          {line(t(key("price.input")), price.input)}
          {line(t(key("price.output")), price.output)}
          {line(t(key("price.cached")), cached)}
        </dl>
      )}
    </Card>
  );
}

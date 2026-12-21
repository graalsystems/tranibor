// SPDX-License-Identifier: Apache-2.0
"use client";

import { useId, useState } from "react";
import { Badge, Button, Field, Input } from "@/components/ui";
import {
  alternativeSentence,
  ASSURANCES,
  HOSTINGS,
  validateAlternative,
  type Alternative,
} from "@/lib/data-policy";
import { useMessages, type MessageKey } from "@/lib/i18n";

const HOSTING_LABEL: Record<(typeof HOSTINGS)[number], MessageKey> = {
  on_premise: "partsB.dataClasses.form.hosting.onPremise",
  vendor: "partsB.dataClasses.form.hosting.vendor",
  aggregator: "partsB.dataClasses.form.hosting.aggregator",
};
const ASSURANCE_LABEL: Record<(typeof ASSURANCES)[number], MessageKey> = {
  contract: "partsB.dataClasses.form.assurance.contract",
  declared: "partsB.dataClasses.form.assurance.declared",
};

const text = (value: string | undefined): string | undefined => (value === undefined || value === "" ? undefined : value);

/** The alternative a form's draft stands for: a blank control leaves its key out. */
function build(draft: {
  tag: string;
  vendor: string;
  provider: string;
  model: string;
  retention: string;
  training: boolean;
  assurance: string[];
  hosting: string[];
  region: string[];
}): Alternative {
  const out: Alternative = {};
  if (text(draft.tag.trim())) out.tag = draft.tag.trim();
  if (text(draft.vendor.trim())) out.vendor = draft.vendor.trim();
  if (text(draft.provider.trim())) out.provider = draft.provider.trim();
  if (text(draft.model.trim())) out.model = draft.model.trim();
  if (draft.retention.trim() !== "") out.max_retention_days = Number(draft.retention);
  if (draft.training) out.training_use = false;
  if (draft.assurance.length > 0) out.assurance = ASSURANCES.filter((a) => draft.assurance.includes(a));
  if (draft.hosting.length > 0) out.hosting = HOSTINGS.filter((h) => draft.hosting.includes(h));
  if (draft.region.length > 0) out.region = draft.region;
  return out;
}

/**
 * One alternative of a class's rule, edited with one control per key and a live preview of its sentence. The
 * checks here mirror the API's so a fault shows before the save; the API still judges.
 */
export function AlternativeForm({
  initial,
  providers,
  title,
  onApply,
  onCancel,
}: {
  initial: Alternative;
  providers: string[];
  title: string;
  onApply: (alternative: Alternative) => void;
  onCancel: () => void;
}) {
  const { t } = useMessages();
  const listId = useId();
  const [draft, setDraft] = useState({
    tag: initial.tag ?? "",
    vendor: initial.vendor ?? "",
    provider: initial.provider ?? "",
    model: initial.model ?? "",
    retention: initial.max_retention_days === undefined ? "" : String(initial.max_retention_days),
    training: initial.training_use === false,
    assurance: [...(initial.assurance ?? [])] as string[],
    hosting: [...(initial.hosting ?? [])] as string[],
    region: [...(initial.region ?? [])],
  });
  const [region, setRegion] = useState("");
  const alternative = build(draft);
  const faults = validateAlternative(t, alternative);
  const set = <K extends keyof typeof draft>(key: K, value: (typeof draft)[K]) => setDraft((d) => ({ ...d, [key]: value }));
  const toggle = (key: "assurance" | "hosting", value: string) =>
    set(key, draft[key].includes(value) ? draft[key].filter((v) => v !== value) : [...draft[key], value]);
  const addRegion = () => {
    const value = region.trim();
    if (value && !draft.region.includes(value)) set("region", [...draft.region, value]);
    setRegion("");
  };
  return (
    <form
      className="space-y-3 rounded-md border border-line bg-surface-sunken p-3"
      aria-label={title}
      data-testid="alternative-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (Object.keys(faults).length === 0) onApply(alternative);
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("partsB.dataClasses.form.tag")} error={faults.tag}>
          {(props) => <Input {...props} value={draft.tag} onChange={(e) => set("tag", e.target.value)} />}
        </Field>
        <Field label={t("partsB.dataClasses.form.vendor")} error={faults.vendor}>
          {(props) => <Input {...props} value={draft.vendor} onChange={(e) => set("vendor", e.target.value)} />}
        </Field>
        <Field label={t("partsB.dataClasses.form.provider")} error={faults.provider}>
          {(props) => (
            <>
              <Input {...props} list={listId} value={draft.provider} onChange={(e) => set("provider", e.target.value)} />
              <datalist id={listId}>
                {providers.map((name) => (
                  <option key={name} value={name} />
                ))}
              </datalist>
            </>
          )}
        </Field>
        <Field label={t("partsB.dataClasses.form.model")} hint={t("partsB.dataClasses.form.modelHint")} error={faults.model}>
          {(props) => <Input {...props} value={draft.model} onChange={(e) => set("model", e.target.value)} />}
        </Field>
        <Field label={t("partsB.dataClasses.form.retention")} error={faults.max_retention_days}>
          {(props) => (
            <div className="flex gap-2">
              <Input
                {...props}
                type="number"
                min={0}
                step={1}
                value={draft.retention}
                onChange={(e) => set("retention", e.target.value)}
              />
              <Button size="sm" onClick={() => set("retention", "0")}>
                {t("partsB.dataClasses.form.keepsNothing")}
              </Button>
            </div>
          )}
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={draft.training} onChange={(e) => set("training", e.target.checked)} />
        {t("partsB.dataClasses.form.training")}
      </label>
      <fieldset className="space-y-1">
        <legend className="text-xs font-medium text-ink-muted">{t("partsB.dataClasses.form.assurance")}</legend>
        {ASSURANCES.map((a) => (
          <label key={a} className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={draft.assurance.includes(a)} onChange={() => toggle("assurance", a)} />
            {t(ASSURANCE_LABEL[a])}
          </label>
        ))}
      </fieldset>
      <fieldset className="space-y-1">
        <legend className="text-xs font-medium text-ink-muted">{t("partsB.dataClasses.form.hosting")}</legend>
        {HOSTINGS.map((h) => (
          <label key={h} className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={draft.hosting.includes(h)} onChange={() => toggle("hosting", h)} />
            {t(HOSTING_LABEL[h])}
          </label>
        ))}
      </fieldset>
      <div className="space-y-1">
        <Field label={t("partsB.dataClasses.form.region")} error={faults.region}>
          {(props) => (
            <div className="flex gap-2">
              <Input
                {...props}
                value={region}
                onChange={(e) => setRegion(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addRegion();
                  }
                }}
              />
              <Button size="sm" onClick={addRegion} disabled={region.trim() === ""}>
                {t("partsB.dataClasses.form.regionAdd")}
              </Button>
            </div>
          )}
        </Field>
        <div className="flex flex-wrap gap-1">
          {draft.region.map((r) => (
            <Badge key={r} tone="neutral" dot={false}>
              <span data-verbatim>{r}</span>
              <button
                type="button"
                className="ml-1 underline"
                aria-label={t("partsB.dataClasses.form.regionRemove", { region: r })}
                onClick={() => set("region", draft.region.filter((x) => x !== r))}
              >
                ×
              </button>
            </Badge>
          ))}
        </div>
      </div>
      <p className="text-sm" data-testid="alternative-preview" aria-live="polite">
        <span className="text-xs font-medium text-ink-muted">{t("partsB.dataClasses.form.preview")}: </span>
        {alternativeSentence(t, alternative)}
      </p>
      <div className="flex gap-2">
        <Button size="sm" tone="primary" type="submit" disabled={Object.keys(faults).length > 0}>
          {t("partsB.dataClasses.form.apply")}
        </Button>
        <Button size="sm" onClick={onCancel}>
          {t("partsB.dataClasses.form.cancel")}
        </Button>
      </div>
    </form>
  );
}

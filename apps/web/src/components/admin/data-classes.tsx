// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { AlternativeForm } from "@/components/admin/data-class-alternative-form";
import { DataPolicyReport } from "@/components/admin/data-policy-report";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { DataClassSelect, useIsOrgAdmin } from "@/components/data-class-field";
import { Button, Card, ErrorNote, Field, ReadState } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import {
  alternativeSentence,
  CLASSES,
  defaultRulesOf,
  modeKey,
  MODES,
  modeValue,
  policyFaults,
  policyProblems,
  samePolicy,
  sameRules,
  type Alternative,
  type Fault,
  type ModeKey,
} from "@/lib/data-policy";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { CLASS_LABEL } from "@/lib/library-model-words";
import { useSession } from "@/lib/session";
import type { DataClass, DataPolicy } from "@/lib/types";

const MODE_LABEL: Record<ModeKey, [MessageKey, MessageKey]> = {
  off: ["partsB.dataClasses.mode.off", "partsB.dataClasses.mode.offNote"],
  report: ["partsB.dataClasses.mode.report", "partsB.dataClasses.mode.reportNote"],
  enforce: ["partsB.dataClasses.mode.enforce", "partsB.dataClasses.mode.enforceNote"],
};

const KEY_LABEL: Record<string, MessageKey> = {
  tag: "partsB.dataClasses.form.tag",
  vendor: "partsB.dataClasses.form.vendor",
  provider: "partsB.dataClasses.form.provider",
  model: "partsB.dataClasses.form.model",
  max_retention_days: "partsB.dataClasses.form.retention",
  training_use: "partsB.dataClasses.form.training",
  assurance: "partsB.dataClasses.form.assurance",
  hosting: "partsB.dataClasses.form.hosting",
  region: "partsB.dataClasses.form.region",
};

type Editing = { class: DataClass; index: number | null };

/** The organisation's data policy: its mode, its default class, its rules in words, and what it does (ADR 0351). */
export function DataClassesPanel() {
  const { org } = useSession();
  const policy = useQuery({ queryKey: ["data-policy", org], queryFn: () => api.dataPolicy(org), retry: false });
  const { t } = useMessages();
  return (
    <div className="space-y-4">
      <div className="max-w-3xl space-y-1 text-sm text-ink-muted">
        <p>{t("partsB.dataClasses.intro.what")}</p>
        <p>{t("partsB.dataClasses.intro.run")}</p>
      </div>
      <ReadState lecture={policy} quoi={t("partsB.dataClasses.reading")} />
      {policy.data && <PolicyEditor org={org} policy={policy.data} />}
    </div>
  );
}

function PolicyEditor({ org, policy }: { org: string; policy: DataPolicy }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const canEdit = useIsOrgAdmin();
  const [base, setBase] = useState(policy);
  const [draft, setDraft] = useState<DataPolicy>(() => structuredClone(policy));
  const [editing, setEditing] = useState<Editing | null>(null);
  const [faults, setFaults] = useState<Fault[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const providers = useQuery({
    queryKey: ["org-providers", org],
    queryFn: () => api.orgProviders(org),
    select: (page) => page.items.map((p) => p.name),
    retry: false,
  });
  const report = useQuery({ queryKey: ["data-policy-report", org], queryFn: () => api.dataPolicyReport(org), retry: false });
  const problems = policyProblems(t, draft.rules);
  const dirty = !samePolicy(draft, base);
  const refusedRows = (report.data?.rows ?? []).filter((r) => r.verdict !== "allowed").length;

  const change = (next: Partial<DataPolicy>) => {
    setSaved(false);
    setDraft((d) => ({ ...d, ...next }));
  };
  const setRules = (c: DataClass, list: Alternative[]) => change({ rules: { ...draft.rules, [c]: list } });

  /** Sends the whole policy; a 422 is placed on the alternative and key it names. */
  async function save(body: DataPolicy): Promise<void> {
    setBusy(true);
    setError(null);
    setFaults([]);
    setSaved(false);
    try {
      const result = await api.saveDataPolicy(org, body);
      setBase(result);
      setDraft(structuredClone(result));
      setEditing(null);
      setSaved(true);
      client.setQueryData(["data-policy", org], result);
      await client.invalidateQueries({ queryKey: ["data-policy-report", org] });
    } catch (cause) {
      const errors = cause instanceof ApiError ? (cause.problem as { errors?: unknown[] }).errors : undefined;
      const found = policyFaults(errors);
      setFaults(found);
      // The API's own sentences when it named nothing the page can place.
      if (found.length === 0 || found.some((f) => f.kind !== "alternative")) {
        setError(cause instanceof Error ? cause.message : t("partsB.dataClasses.refused"));
      }
      throw cause;
    } finally {
      setBusy(false);
    }
  }
  const saveQuietly = () => save(draft).catch(() => undefined);

  function pickMode(key: ModeKey) {
    if (key === modeKey(draft.mode)) return;
    if (key === "enforce") setConfirming(true);
    else change({ mode: modeValue(key) });
  }

  const faultsOf = (c: DataClass, index: number) => faults.filter((f) => f.kind === "alternative" && f.class === c && f.index === index);

  return (
    <div className="space-y-4" data-testid="data-classes">
      {!canEdit && (
        <p className="text-sm text-ink-muted" data-testid="data-classes-read-only">
          {t("partsB.dataClasses.readOnly")}
        </p>
      )}
      <Card title={t("partsB.dataClasses.mode.title")}>
        <fieldset className="space-y-2" disabled={!canEdit || busy}>
          <legend className="sr-only">{t("partsB.dataClasses.mode.title")}</legend>
          {MODES.map((key) => {
            const [name, note] = MODE_LABEL[key];
            return (
              <div key={key} className="flex items-start gap-2 text-sm">
                <input
                  type="radio"
                  id={`data-policy-mode-${key}`}
                  name="data-policy-mode"
                  className="mt-1"
                  aria-describedby={`data-policy-mode-${key}-note`}
                  checked={modeKey(draft.mode) === key}
                  onChange={() => pickMode(key)}
                />
                <div>
                  <label htmlFor={`data-policy-mode-${key}`} className="font-medium">
                    {t(name)}
                  </label>
                  <p id={`data-policy-mode-${key}-note`} className="text-xs text-ink-muted">
                    {t(note)}
                  </p>
                </div>
              </div>
            );
          })}
        </fieldset>
      </Card>
      <Card title={t("partsB.dataClasses.default.title")}>
        <Field label={t("partsB.dataClasses.default.title")} hint={t("partsB.dataClasses.default.note")}>
          {(props) => (
            <DataClassSelectOnly
              {...props}
              value={draft.default_class}
              disabled={!canEdit || busy}
              onChange={(value) => change({ default_class: value })}
            />
          )}
        </Field>
      </Card>
      <section className="space-y-3" aria-label={t("partsB.dataClasses.rules.title")}>
        <h2 className="text-sm font-semibold">{t("partsB.dataClasses.rules.title")}</h2>
        <p className="text-xs text-ink-muted">{t("partsB.dataClasses.rules.lead")}</p>
        {CLASSES.map((c) => {
          const list = draft.rules[c];
          const className = t(CLASS_LABEL[c]);
          return (
            <Card key={c} title={className} data-testid={`rules-${c}`}>
              <ol className="space-y-2">
                {list.map((alternative, index) => (
                  <li key={index} data-testid={`alternative-${c}-${index}`}>
                    {index > 0 && <p className="mb-1 text-xs font-medium text-ink-muted">{t("partsB.dataClasses.orElse")}</p>}
                    {editing?.class === c && editing.index === index ? (
                      <AlternativeForm
                        initial={alternative}
                        providers={providers.data ?? []}
                        title={t("partsB.dataClasses.rules.editNamed", { n: index + 1, class: className })}
                        onCancel={() => setEditing(null)}
                        onApply={(next) => {
                          setRules(c, list.map((x, i) => (i === index ? next : x)));
                          setEditing(null);
                        }}
                      />
                    ) : (
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <p className="min-w-0 flex-1 text-sm">{alternativeSentence(t, alternative)}</p>
                        {canEdit && (
                          <span className="flex gap-1">
                            <Button
                              size="sm"
                              aria-label={t("partsB.dataClasses.rules.editNamed", { n: index + 1, class: className })}
                              onClick={() => setEditing({ class: c, index })}
                            >
                              {t("partsB.dataClasses.rules.edit")}
                            </Button>
                            <Button
                              size="sm"
                              tone="danger"
                              aria-label={t("partsB.dataClasses.rules.removeNamed", { n: index + 1, class: className })}
                              onClick={() => {
                                setEditing(null);
                                setRules(c, list.filter((_, i) => i !== index));
                              }}
                            >
                              {t("partsB.dataClasses.rules.remove")}
                            </Button>
                          </span>
                        )}
                      </div>
                    )}
                    {faultsOf(c, index).map((f, i) =>
                      f.kind === "alternative" ? (
                        <p key={i} role="alert" className="mt-1 text-xs text-failed-ink" data-testid={`fault-${c}-${index}-${f.key}`}>
                          {KEY_LABEL[f.key] ? `${t(KEY_LABEL[f.key]!)}: ` : ""}
                          {f.message}
                        </p>
                      ) : null,
                    )}
                  </li>
                ))}
              </ol>
              {problems[c] && (
                <p role="alert" className="mt-2 text-xs text-failed-ink" data-testid={`problem-${c}`}>
                  {problems[c]}
                </p>
              )}
              {editing?.class === c && editing.index === null && (
                <div className="mt-2">
                  <AlternativeForm
                    initial={{}}
                    providers={providers.data ?? []}
                    title={t("partsB.dataClasses.rules.add")}
                    onCancel={() => setEditing(null)}
                    onApply={(next) => {
                      setRules(c, [...list, next]);
                      setEditing(null);
                    }}
                  />
                </div>
              )}
              {canEdit && (
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button size="sm" onClick={() => setEditing({ class: c, index: null })}>
                    {t("partsB.dataClasses.rules.add")}
                  </Button>
                  <Button
                    size="sm"
                    disabled={sameRules(list, defaultRulesOf(c))}
                    aria-label={`${t("partsB.dataClasses.rules.reset")} (${className})`}
                    onClick={() => {
                      setEditing(null);
                      setRules(c, defaultRulesOf(c));
                    }}
                  >
                    {t("partsB.dataClasses.rules.reset")}
                  </Button>
                </div>
              )}
            </Card>
          );
        })}
      </section>
      {canEdit && (
        <div className="flex flex-wrap items-center gap-3">
          <Button tone="primary" onClick={() => void saveQuietly()} disabled={busy || !dirty || Object.keys(problems).length > 0}>
            {t("partsB.dataClasses.save")}
          </Button>
          {saved && (
            <p role="status" className="text-sm text-ink-muted">
              {t("partsB.dataClasses.saved")}
            </p>
          )}
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      {faults.filter((f) => f.kind === "general" || f.kind === "field").length > 0 && (
        <ul className="space-y-1 text-sm text-failed-ink" data-testid="policy-faults">
          {faults.map((f, i) => (f.kind !== "alternative" ? <li key={i}>{f.message}</li> : null))}
        </ul>
      )}
      <ConfirmDialog
        open={confirming}
        title={t("partsB.dataClasses.confirm.title")}
        confirm={t("partsB.dataClasses.confirm.verb")}
        cancel={t("partsB.dataClasses.confirm.cancel")}
        failed={t("partsB.dataClasses.refused")}
        onClose={() => setConfirming(false)}
        action={() => save({ ...draft, mode: "enforce" })}
      >
        <p>{t("partsB.dataClasses.confirm.body")}</p>
        {report.data && refusedRows > 0 && (
          <p className="mt-2 font-medium text-ink" data-testid="enforce-count">
            {refusedRows === 1
              ? t("partsB.dataClasses.confirm.count.one")
              : t("partsB.dataClasses.confirm.count.many", { n: refusedRows })}
          </p>
        )}
      </ConfirmDialog>
      <section className="space-y-2" aria-label={t("partsB.dataClasses.report.title")}>
        <h2 className="text-sm font-semibold">{t("partsB.dataClasses.report.title")}</h2>
        <ReadState lecture={report} quoi={t("partsB.dataClasses.report.reading")} />
        {report.data?.truncated && <p role="status">{t("partsB.dataClasses.report.cut")}</p>}
        {report.data && <DataPolicyReport rows={report.data.rows} />}
      </section>
    </div>
  );
}

/** The default class: the three classes and nothing else (a default is always one of them). */
function DataClassSelectOnly(props: {
  id: string;
  value: DataClass;
  disabled?: boolean;
  onChange: (value: DataClass) => void;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean;
}) {
  const { value, onChange, ...rest } = props;
  return <DataClassSelect {...rest} value={value} unset="" onChange={(v) => v && onChange(v)} hideUnset />;
}

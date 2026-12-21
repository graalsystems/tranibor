// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button, ErrorNote, Field, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { CLASSES } from "@/lib/data-policy";
import { useMessages } from "@/lib/i18n";
import { CLASS_LABEL } from "@/lib/library-model-words";
import { isOrgAdminOf } from "@/lib/knowledge";
import { useSession } from "@/lib/session";
import type { DataClass } from "@/lib/types";

/** The class of data a source is classified at (ADR 0351): the lower the rank, the less sensitive. */
export const classRank = (c: DataClass): number => CLASSES.indexOf(c);

/** The adjective of a class, said inside a sentence ("internal data"). */
export function useClassName() {
  const { t } = useMessages();
  return (c: DataClass) => t(`partsB.dataClasses.name.${c}` as const);
}

/** Whether the person administers the organisation: the API stays the judge, this decides what is offered. */
export function useIsOrgAdmin(): boolean {
  const { me, org } = useSession();
  return isOrgAdminOf(me?.memberships ?? [], org);
}

/** The organisation's default class, which a source with none takes; the core's `internal` until it is read. */
export function useDefaultClass(): DataClass {
  const { org } = useSession();
  const policy = useQuery({ queryKey: ["data-policy", org], queryFn: () => api.dataPolicy(org), retry: false });
  return policy.data?.default_class ?? "internal";
}

/** A select of the three classes, with one more option for "none" (a value of `""`) worded by the caller. */
export function DataClassSelect({
  id,
  label,
  value,
  unset,
  onChange,
  disabled,
  hideUnset,
  ...aria
}: {
  id?: string;
  label?: string;
  value: DataClass | null;
  unset: string;
  onChange: (value: DataClass | null) => void;
  disabled?: boolean;
  /** The value is always one of the three classes: no "not set" option. */
  hideUnset?: boolean;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean;
}) {
  const { t } = useMessages();
  return (
    <Select
      id={id}
      aria-label={id ? undefined : label}
      value={value ?? ""}
      disabled={disabled}
      onChange={(event) => onChange(event.target.value === "" ? null : (event.target.value as DataClass))}
      {...aria}
    >
      {!hideUnset && <option value="">{unset}</option>}
      {CLASSES.map((c) => (
        <option key={c} value={c}>
          {t(CLASS_LABEL[c])}
        </option>
      ))}
    </Select>
  );
}

/**
 * The "Data class" of a source the organisation classifies: a select with "not set", the class its server
 * declares when it does (and a warning when the choice goes below it), saved by a button through the
 * resource's own PATCH. Read-only, with the sentence for who may change it, when the person may not.
 */
export function ClassifyField({
  label,
  testId,
  stored,
  unset,
  declared,
  canEdit,
  onSave,
}: {
  label: string;
  testId: string;
  stored: DataClass | null | undefined;
  unset: string;
  declared?: DataClass | null;
  canEdit: boolean;
  onSave: (value: DataClass | null) => Promise<void>;
}) {
  const { t } = useMessages();
  const name = useClassName();
  const [draft, setDraft] = useState<DataClass | null>(stored ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const changed = draft !== (stored ?? null);
  const lower = declared && draft && classRank(draft) < classRank(declared) ? declared : null;
  async function save() {
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      await onSave(draft);
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("partsB.dataClassField.refused"));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="space-y-2" data-testid={testId}>
      {declared && (
        <p className="text-xs text-ink-muted" data-testid={`${testId}-declared`}>
          {t("partsB.dataClassField.declared", { class: name(declared) })}
        </p>
      )}
      <Field label={label}>
        {(props) => (
          <DataClassSelect {...props} value={draft} unset={unset} disabled={!canEdit || busy} onChange={setDraft} />
        )}
      </Field>
      {lower && (
        <p role="alert" className="max-w-3xl text-xs text-waiting-ink" data-testid={`${testId}-warning`}>
          {t("partsB.dataClassField.warning", { declared: name(lower) })}
        </p>
      )}
      {canEdit ? (
        <Button size="sm" tone="primary" onClick={() => void save()} disabled={busy || !changed}>
          {t("partsB.dataClassField.save")}
        </Button>
      ) : (
        <p className="text-xs text-ink-muted">{t("partsB.dataClassField.adminOnly")}</p>
      )}
      {saved && !changed && (
        <p role="status" className="text-xs text-ink-muted">
          {t("partsB.dataClassField.saved")}
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

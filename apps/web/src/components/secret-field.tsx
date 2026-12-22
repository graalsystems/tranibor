// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { FieldHelp } from "@/components/info-tip";
import { docLink, type JsonSchema } from "@/components/schema-form";
import { Button, ErrorNote, Input } from "@/components/ui";
import { relative } from "@/lib/format";
import { translate, useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import type { ConnectorSecretState } from "@/lib/types";

/** A secret reference, not a value: `scheme:rest` (`env:JIRA_TOKEN`). */
export function isReference(value: string): boolean {
  return /^[a-z][a-z0-9-]{1,31}:.+$/.test(value);
}

/**
 * What a person typed for one secret field: a VALUE (sealed by the platform, never shown again) or a
 * REFERENCE (`env:NAME`, for an operator who prefers a vault). ADR 0058.
 */
export type SecretDraft = { mode: "value" | "reference"; text: string };

export const EMPTY_DRAFT: SecretDraft = { mode: "value", text: "" };

const english: Translate = (key, values) => translate("en", key, values);

/** Why a draft cannot be sent, or null: a reference must look like one, a value must not be empty. */
export function problemOfDraft(
  draft: SecretDraft,
  t: Translate = english,
): string | null {
  if (!draft.text) return null;
  if (draft.mode === "reference" && !isReference(draft.text)) {
    return t("partsB.secretField.referenceExpected");
  }
  return null;
}

/** The line under a configured secret: where it comes from, and when it last changed. Never the value. */
export function stateLine(
  state: ConnectorSecretState,
  t: Translate = english,
): string {
  if (state.source === "reference")
    return t("partsB.secretField.referenceLine", {
      reference: state.reference ?? "",
    }).trim();
  if (state.version == null) return t("partsB.secretField.missing");
  const when = relative(state.rotated_at);
  return state.rotated_by
    ? t("partsB.secretField.rotatedBy", { when, who: state.rotated_by })
    : t("partsB.secretField.rotated", { when });
}

function DraftInput({
  field,
  draft,
  onChange,
  allowReference,
  onEnter,
}: {
  field: string;
  draft: SecretDraft;
  onChange: (draft: SecretDraft) => void;
  allowReference: boolean;
  onEnter?: () => void;
}) {
  const { t } = useMessages();
  const label = field.replaceAll("_", " ");
  const problem = problemOfDraft(draft, t);
  return (
    <div className="space-y-1">
      <Input
        className="w-full font-mono"
        // A value is a password: no autofill of the person's own login, no spellcheck, never echoed.
        type={draft.mode === "value" ? "password" : "text"}
        autoComplete="new-password"
        spellCheck={false}
        aria-label={
          draft.mode === "value"
            ? t("partsB.secretField.valueLabel", { field: label })
            : t("partsB.secretField.referenceLabel", { field: label })
        }
        placeholder={
          draft.mode === "value"
            ? t("partsB.secretField.valuePlaceholder")
            : "env:NAME"
        }
        value={draft.text}
        onChange={(event) => onChange({ ...draft, text: event.target.value })}
        onKeyDown={(event) => {
          // Enter saves THIS secret, not a form that happens to surround the field.
          if (event.key === "Enter" && onEnter) {
            event.preventDefault();
            onEnter();
          }
        }}
      />
      <p className="text-xs text-ink-muted">
        {draft.mode === "value"
          ? t("partsB.secretField.valueHint")
          : t("partsB.secretField.referenceHint")}{" "}
        {allowReference && (
          <button
            type="button"
            className="underline"
            onClick={() =>
              onChange({
                mode: draft.mode === "value" ? "reference" : "value",
                text: "",
              })
            }
          >
            {draft.mode === "value"
              ? t("partsB.secretField.useReference")
              : t("partsB.secretField.useValue")}
          </button>
        )}
      </p>
      {problem && (
        <p className="text-xs text-danger-text" role="alert">
          {problem}
        </p>
      )}
    </div>
  );
}

/**
 * One secret field of a connector (ADR 0058).
 *
 * - Without `state` (declaring): an input whose draft goes up through `onChange`.
 * - With `onSave` (a field of an existing connector): the line "set · rotated 3 days ago by x" (or "not
 *   set"), then Replace (an empty input, never prefilled: the value is not known to the console) and
 *   Clear. `onSave` and `onClear` do the call; the field shows their error.
 */
export function SecretField({
  field,
  state,
  draft,
  onChange,
  onSave,
  onClear,
  allowReference = true,
  hint,
}: {
  field: string;
  /** The field's schema property: its title, description, `x-help` and `x-link` are shown under the line. */
  hint?: JsonSchema | undefined;
  state?: ConnectorSecretState | undefined;
  draft?: SecretDraft;
  onChange?: (draft: SecretDraft) => void;
  onSave?: (draft: SecretDraft) => Promise<void>;
  onClear?: () => Promise<void>;
  allowReference?: boolean;
}) {
  const { t } = useMessages();
  const label = hint?.title ?? field.replaceAll("_", " ");
  const [editing, setEditing] = useState(false);
  const [own, setOwn] = useState<SecretDraft>(EMPTY_DRAFT);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!state && !onSave) {
    return (
      <div className="space-y-1" data-testid={`secret-${field}`}>
        <span className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
          <span className="text-xs text-ink-muted">{label}</span>
          {hint && <SecretHelp hint={hint} label={label} />}
        </span>
        <DraftInput
          field={field}
          draft={draft ?? EMPTY_DRAFT}
          onChange={(next) => onChange?.(next)}
          allowReference={allowReference}
        />
        {hint && <SecretHint hint={hint} field={field} />}
      </div>
    );
  }

  async function run(action: () => Promise<void>, done?: () => void) {
    setError(null);
    setBusy(true);
    try {
      await action();
      done?.();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("partsB.secretField.refused"),
      );
    } finally {
      setBusy(false);
    }
  }

  const submit = () =>
    run(
      () => onSave!(own),
      () => {
        setEditing(false);
        setOwn(EMPTY_DRAFT);
      },
    );

  return (
    <div className="space-y-1" data-testid={`secret-${field}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="flex w-40 flex-wrap items-center gap-x-1.5 gap-y-0.5">
          <span className="text-xs text-ink-muted">{label}</span>
          {hint && <SecretHelp hint={hint} label={label} />}
        </span>
        <span className="text-sm" data-testid={`secret-state-${field}`}>
          {state ? stateLine(state, t) : t("partsB.secretField.notSet")}
        </span>
        {!editing && (
          <span className="ml-auto inline-flex gap-2">
            {onSave && (
              <Button size="sm" onClick={() => setEditing(true)}>
                {state
                  ? t("partsB.secretField.replace")
                  : t("partsB.secretField.set")}
              </Button>
            )}
            {onClear && state && (
              <Button
                size="sm"
                disabled={busy}
                onClick={() => void run(onClear)}
              >
                {t("partsB.secretField.clear")}
              </Button>
            )}
          </span>
        )}
      </div>
      {hint && <SecretHint hint={hint} field={field} />}
      {editing && onSave && (
        // A div, not a form: this field also lives inside the project connector's own form, and
        // forms do not nest. Enter saves the secret, not the surrounding form.
        <div className="space-y-2">
          <DraftInput
            field={field}
            draft={own}
            onChange={setOwn}
            allowReference={allowReference}
            onEnter={() => {
              if (own.text && problemOfDraft(own, t) === null) void submit();
            }}
          />
          <div className="flex gap-2">
            <Button
              size="sm"
              tone="primary"
              disabled={busy || !own.text || problemOfDraft(own, t) !== null}
              onClick={() => void submit()}
            >
              {t("partsB.secretField.save")}
            </Button>
            <Button
              size="sm"
              onClick={() => {
                setEditing(false);
                setOwn(EMPTY_DRAFT);
                setError(null);
              }}
            >
              {t("partsB.secretField.cancel")}
            </Button>
          </div>
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

/** The plugin's description behind an (i) next to the field's name, and the page where the value is found (S91-34). */
function SecretHelp({ hint, label }: { hint: JsonSchema; label: string }) {
  return <FieldHelp label={label} description={hint.description} link={docLink(hint["x-link"])} />;
}

/** The field's one line of help (`x-help`), under it. */
function SecretHint({ hint, field }: { hint: JsonSchema; field: string }) {
  const help = typeof hint["x-help"] === "string" ? hint["x-help"].trim() : "";
  if (!help) return null;
  return (
    <p className="text-xs text-ink-muted" data-testid={`secret-help-${field}`}>
      {help}
    </p>
  );
}

/** The body fields a set of drafts turn into: values to seal, references to keep. */
export function bodyOfDrafts(drafts: Record<string, SecretDraft>): {
  secret_values: Record<string, string>;
  secret_refs: Record<string, string>;
} {
  const secret_values: Record<string, string> = {};
  const secret_refs: Record<string, string> = {};
  for (const [field, draft] of Object.entries(drafts)) {
    if (!draft.text) continue;
    (draft.mode === "value" ? secret_values : secret_refs)[field] = draft.text;
  }
  return { secret_values, secret_refs };
}

/** `api_key.3` -> ["api_key", 3]; `api_key` -> ["api_key", 1] (ADR 0089). */
function slotOf(name: string): [string, number] {
  const m = /^(.+)\.(\d+)$/.exec(name);
  return m ? [m[1] ?? name, Number(m[2])] : [name, 1];
}

/** Secret field names in slot order: `api_key`, `api_key.2` … `api_key.10`, then the next field. */
export function inSlotOrder(names: string[]): string[] {
  return [...new Set(names)].sort((a, b) => {
    const [fa, na] = slotOf(a);
    const [fb, nb] = slotOf(b);
    return fa === fb ? na - nb : fa < fb ? -1 : 1;
  });
}

/** The first free slot of a pooled field among `taken`, or null when all ten are used (ADR 0089). */
export function nextSlot(field: string, taken: string[]): string | null {
  if (!taken.includes(field)) return field;
  for (let n = 2; n <= 10; n += 1) {
    if (!taken.includes(`${field}.${n}`)) return `${field}.${n}`;
  }
  return null;
}

/**
 * "Add a key" under a pooled field (ADR 0089): the connector uses its keys in turn and moves to the
 * next when one is rate limited or refused. A key is replaced without a gap: add the new one, then
 * clear the old.
 */
export function AddKey({
  field,
  taken,
  onAdd,
}: {
  field: string;
  taken: string[];
  onAdd: (slot: string) => void;
}) {
  const { t } = useMessages();
  const slot = nextSlot(field, taken);
  const label = field.replaceAll("_", " ");
  if (slot === null)
    return (
      <p className="text-xs text-ink-muted">
        {t("partsB.secretField.full", { field: label })}
      </p>
    );
  return (
    <Button
      size="sm"
      onClick={() => onAdd(slot)}
      aria-label={t("partsB.secretField.addKeyTo", { field: label })}
    >
      {t("partsB.secretField.addKey")}
    </Button>
  );
}

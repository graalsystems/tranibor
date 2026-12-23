// SPDX-License-Identifier: Apache-2.0
"use client";

import { Input, Select, Textarea } from "@/components/ui";
import {
  buildSchema,
  readChoices,
  readLimits,
  type Built,
  type Choice,
  type Choices,
  type DeclaredArgument,
  type Limit,
  type Scalar,
} from "@/lib/grant-limits";
import { useMessages, type MessageKey } from "@/lib/i18n";

/**
 * What one chosen operation is limited to: the fields' choices, or, once the person wrote under Advanced, their
 * text, which is then what is sent, exactly as written.
 */
export interface Draft {
  choices: Choices;
  text: string | null;
}

export const NO_LIMIT: Draft = { choices: {}, text: null };

/** The written text as the schema to send: nothing for an empty text; not ok for anything but a JSON object. */
function parsed(
  text: string,
): { ok: true; schema: Record<string, unknown> | null } | { ok: false } {
  if (!text.trim()) return { ok: true, schema: null };
  try {
    const value: unknown = JSON.parse(text);
    return typeof value === "object" && value !== null && !Array.isArray(value)
      ? { ok: true, schema: value as Record<string, unknown> }
      : { ok: false };
  } catch {
    return { ok: false };
  }
}

/** What would be sent for a draft, or why it cannot be sent yet. */
export function sent(
  draft: Draft,
  declared: DeclaredArgument[],
): Built | { ok: false; problem: "badJson" } {
  if (draft.text === null) return buildSchema(draft.choices, declared);
  const written = parsed(draft.text);
  return written.ok ? written : { ok: false, problem: "badJson" };
}

type T = ReturnType<typeof useMessages>["t"];

function said(t: T, value: Scalar): string {
  if (typeof value === "boolean")
    return t(`admin.automationGrants.limits.${value ? "true" : "false"}`);
  return value === "" ? '""' : String(value);
}

function phrase(t: T, limit: Limit): string {
  const name = limit.argument;
  if (!("type" in limit))
    return t("admin.automationGrants.limits.equals", {
      name,
      values: limit.values
        .map((value) => said(t, value))
        .join(t("admin.automationGrants.limits.or")),
    });
  const { min, max } = limit;
  const key: MessageKey =
    min === undefined
      ? "admin.automationGrants.limits.atMost"
      : max === undefined
        ? "admin.automationGrants.limits.atLeast"
        : "admin.automationGrants.limits.between";
  return t(key, { name, min: String(min), max: String(max) });
}

/** A granted operation's limit, as a sentence; a rule no sentence says is shown as written, behind a disclosure. */
export function LimitSentence({
  name,
  schema,
}: {
  name: string;
  schema: unknown;
}) {
  const { t } = useMessages();
  const limits = readLimits(schema);
  return (
    <li>
      <span className="font-mono">{name}</span>
      {": "}
      {limits === null ? (
        <>
          {t("admin.automationGrants.limits.custom")}
          <details>
            <summary className="cursor-pointer text-ink-muted">
              {t("admin.automationGrants.limits.showRule", { name })}
            </summary>
            <pre className="whitespace-pre-wrap break-all text-xs">
              {JSON.stringify(schema, null, 2)}
            </pre>
          </details>
        </>
      ) : limits.length === 0 ? (
        t("admin.automationGrants.limits.none")
      ) : (
        t("admin.automationGrants.limits.only", {
          limits: limits
            .map((limit) => phrase(t, limit))
            .join(t("admin.automationGrants.limits.and")),
        })
      )}
    </li>
  );
}

/** One argument: its limit's kind, then the fields that kind takes. */
function ArgumentRow({
  operation,
  argument,
  choice,
  disabled,
  onChange,
}: {
  operation: string;
  argument: DeclaredArgument;
  choice: Choice;
  disabled: boolean;
  onChange: (choice: Choice) => void;
}) {
  const { t } = useMessages();
  const names = { name: argument.name, operation };
  const { kind, choices } = argument;
  const numeric = kind === "number" || kind === "integer";
  const mode =
    choice.mode === "is"
      ? String(choice.value)
      : choice.mode === "choices"
        ? "values"
        : choice.mode;

  function pickMode(next: string) {
    if (next === "true" || next === "false")
      onChange({ mode: "is", value: next === "true" });
    else if (next === "range") onChange({ mode: "range", min: "", max: "" });
    else if (next === "values")
      onChange(
        choices
          ? { mode: "choices", picked: [] }
          : { mode: "values", text: "" },
      );
    else onChange({ mode: "none" });
  }

  return (
    <div
      className="space-y-1"
      data-testid={`limit-${operation}-${argument.name}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono">{argument.name}</span>
        {argument.description ? (
          <span className="text-ink-muted">{argument.description}</span>
        ) : null}
        {kind === "other" ? (
          <span className="text-ink-muted">
            {t("admin.automationGrants.limits.advancedOnly")}
          </span>
        ) : (
          <Select
            aria-label={t("admin.automationGrants.limits.modeOf", names)}
            value={mode}
            disabled={disabled}
            onChange={(event) => pickMode(event.target.value)}
          >
            <option value="none">
              {t("admin.automationGrants.limits.modeNone")}
            </option>
            {kind === "boolean" ? (
              <>
                <option value="true">
                  {t("admin.automationGrants.limits.modeTrue")}
                </option>
                <option value="false">
                  {t("admin.automationGrants.limits.modeFalse")}
                </option>
              </>
            ) : (
              <option value="values">
                {t("admin.automationGrants.limits.modeValues")}
              </option>
            )}
            {numeric ? (
              <option value="range">
                {t("admin.automationGrants.limits.modeRange")}
              </option>
            ) : null}
          </Select>
        )}
      </div>
      {choice.mode === "values" ? (
        <Textarea
          aria-label={t("admin.automationGrants.limits.valuesOf", names)}
          placeholder={t("admin.automationGrants.limits.onePerLine")}
          rows={2}
          value={choice.text}
          disabled={disabled}
          onChange={(event) =>
            onChange({ mode: "values", text: event.target.value })
          }
        />
      ) : null}
      {choice.mode === "choices" ? (
        <fieldset className="flex flex-wrap gap-3" disabled={disabled}>
          <legend className="sr-only">
            {t("admin.automationGrants.limits.valuesOf", names)}
          </legend>
          {(choices ?? []).map((value) => (
            <label key={String(value)} className="flex items-center gap-1">
              <input
                type="checkbox"
                checked={choice.picked.includes(value)}
                onChange={(event) =>
                  onChange({
                    mode: "choices",
                    // In the order the operation declares them.
                    picked: (choices ?? []).filter((v) =>
                      v === value
                        ? event.target.checked
                        : choice.picked.includes(v),
                    ),
                  })
                }
              />
              {said(t, value)}
            </label>
          ))}
        </fieldset>
      ) : null}
      {choice.mode === "range" ? (
        <div className="flex flex-wrap gap-2">
          {(["min", "max"] as const).map((bound) => (
            // A text field: a number field gives an empty value for what it cannot read, dropping the bound.
            <Input
              key={bound}
              inputMode="decimal"
              aria-label={t(`admin.automationGrants.limits.${bound}Of`, names)}
              placeholder={t(`admin.automationGrants.limits.${bound}`)}
              value={choice[bound]}
              disabled={disabled}
              onChange={(event) =>
                onChange({ ...choice, [bound]: event.target.value })
              }
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}

/**
 * The limits of one chosen operation (S108-08): a row per declared argument, the JSON Schema they make under
 * Advanced, and a warning while nothing is limited. A text the fields cannot say leaves them off and is sent as is.
 */
export function OperationLimits({
  operation,
  declared,
  reading,
  draft,
  onChange,
}: {
  operation: string;
  declared: DeclaredArgument[];
  /** The arguments' types: still read, not readable, or there. */
  reading: "loading" | "error" | "done";
  draft: Draft;
  onChange: (draft: Draft) => void;
}) {
  const { t } = useMessages();
  const result = sent(draft, declared);
  const written = draft.text === null ? null : parsed(draft.text);
  const choices =
    written === null
      ? draft.choices
      : written.ok
        ? readChoices(written.schema, declared)
        : null;
  const unlimited =
    result.ok &&
    (result.schema === null || readLimits(result.schema)?.length === 0);
  const text =
    draft.text ??
    (result.ok && result.schema ? JSON.stringify(result.schema, null, 2) : "");

  return (
    <div className="space-y-2 border-l border-line pl-4">
      <fieldset className="space-y-2">
        <legend className="font-medium">
          {t("admin.automationGrants.limits.title")}
        </legend>
        {reading === "loading" ? (
          <p role="status" className="text-ink-muted">
            {t("admin.automationGrants.limits.reading")}
          </p>
        ) : reading === "error" ? (
          <p role="alert">{t("admin.automationGrants.limits.unreadable")}</p>
        ) : declared.length === 0 ? (
          <p className="text-ink-muted">
            {t("admin.automationGrants.limits.noArgument")}
          </p>
        ) : (
          <>
            <p className="text-ink-muted">
              {t("admin.automationGrants.limits.leftOut")}
            </p>
            {written && !choices ? (
              <p role="status">
                {t(
                  `admin.automationGrants.limits.${written.ok ? "handWritten" : "badJson"}`,
                )}
              </p>
            ) : null}
            {declared.map((argument) => (
              <ArgumentRow
                key={argument.name}
                operation={operation}
                argument={argument}
                choice={choices?.[argument.name] ?? { mode: "none" }}
                disabled={choices === null}
                onChange={(choice) =>
                  onChange({
                    choices: { ...choices, [argument.name]: choice },
                    text: null,
                  })
                }
              />
            ))}
          </>
        )}
      </fieldset>
      <details>
        <summary className="cursor-pointer">
          {t("admin.automationGrants.limits.advanced")}
        </summary>
        <Textarea
          aria-label={t("admin.automationGrants.constraintFor", {
            name: operation,
          })}
          className="mt-1 font-mono"
          rows={6}
          value={text}
          onChange={(event) =>
            onChange({ choices: {}, text: event.target.value })
          }
        />
      </details>
      {unlimited ? (
        <p role="status" data-testid={`no-limit-${operation}`}>
          {t("admin.automationGrants.limits.warning")}
        </p>
      ) : null}
    </div>
  );
}

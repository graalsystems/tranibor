// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The form of the apps (S112-12), from a JSON Schema: one column, in the order `x-order` says, native
 * fields, labels above, errors in words. The blocks (S112-31) and the start of a piece of work (S112-32)
 * both use it, and neither owns it. It holds no values of its own: the caller does.
 */
import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Input, Select, Textarea } from "@/components/ui-base";
import {
  useAppMessages,
  type AppLanguage,
  type AppWords,
} from "@/lib/apps/i18n";
import { cn } from "@/lib/cn";

export type AppFieldValues = Record<string, unknown>;
export type AppFieldErrors = Record<string, string>;
type Schema = Record<string, unknown>;
type Choice = { value: unknown; label: string };

const object = (value: unknown): Schema =>
  typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Schema)
    : {};
const words = (value: unknown): string | undefined =>
  typeof value === "string" && value !== "" ? value : undefined;
const empty = (value: unknown) =>
  value === undefined || value === null || value === "";

/** The fields in the order `x-order` says; those it leaves out follow, as the schema holds them. */
export function fieldNames(schema: Schema): string[] {
  const properties = Object.keys(object(schema.properties));
  const said = Array.isArray(schema["x-order"]) ? schema["x-order"] : [];
  const first = said.filter(
    (name): name is string => typeof name === "string" && properties.includes(name),
  );
  return [...new Set([...first, ...properties])];
}

const spec = (schema: Schema, name: string): Schema =>
  object(object(schema.properties)[name]);
const required = (schema: Schema, name: string): boolean =>
  Array.isArray(schema.required) && schema.required.includes(name);

/** What an empty form starts from: the schema's defaults, and "no" for a required yes or no. */
export function fieldDefaults(schema: Schema): AppFieldValues {
  const values: AppFieldValues = {};
  for (const name of fieldNames(schema)) {
    const field = spec(schema, name);
    if (field.default !== undefined) values[name] = field.default;
    else if (field.type === "boolean" && required(schema, name))
      values[name] = false;
  }
  return values;
}

function choicesOf(field: Schema): Choice[] | null {
  if (Array.isArray(field.enum))
    return field.enum
      .filter((value) => value !== null)
      .map((value) => ({ value, label: String(value) }));
  const branches = field.oneOf ?? field.anyOf;
  if (!Array.isArray(branches)) return null;
  const labelled = branches.map(object).filter((b) => b.const !== undefined);
  return labelled.length === 0
    ? null
    : labelled.map((b) => ({
        value: b.const,
        label: words(b.title) ?? String(b.const),
      }));
}

const types = (field: Schema): unknown[] =>
  Array.isArray(field.type) ? field.type : [field.type];
const isNumber = (field: Schema) =>
  types(field).includes("number") || types(field).includes("integer");

/**
 * A number as a person writes it: a decimal comma in French, thousands set off by commas in English.
 * Undefined when it is not one: "12,5" in English is refused rather than guessed.
 */
export function readNumber(text: string, locale: AppLanguage): number | undefined {
  let plain = text.replace(/\s/g, "");
  if (locale === "fr") plain = plain.replace(",", ".");
  else if (/^-?\d{1,3}(,\d{3})+(\.\d*)?$/.test(plain))
    plain = plain.replaceAll(",", "");
  if (!/^-?(\d+(\.\d*)?|\.\d+)$/.test(plain)) return undefined;
  const number = Number(plain);
  return Number.isFinite(number) ? number : undefined;
}

/** What is wrong, by field, in the person's words: a required field left empty, a number that is not one. */
export function fieldErrors(
  schema: Schema,
  values: AppFieldValues,
  t: AppWords,
): AppFieldErrors {
  const errors: AppFieldErrors = {};
  for (const name of fieldNames(schema)) {
    const field = spec(schema, name);
    const value = values[name];
    if (empty(value)) {
      if (required(schema, name)) errors[name] = t("appsFields.required");
      continue;
    }
    if (!isNumber(field) || choicesOf(field)) continue;
    // What the fields could not read stays a string; a number sent by the server may be one too.
    const number =
      typeof value === "number" ? value : readNumber(String(value), "en");
    if (number === undefined) errors[name] = t("appsFields.notANumber");
    else if (types(field).includes("integer") && !Number.isInteger(number))
      errors[name] = t("appsFields.notWhole");
    else if (typeof field.minimum === "number" && number < field.minimum)
      errors[name] = t("appsFields.tooSmall", { min: field.minimum });
    else if (typeof field.maximum === "number" && number > field.maximum)
      errors[name] = t("appsFields.tooLarge", { max: field.maximum });
  }
  return errors;
}

/** A field's native thumb size, and a text large enough that a phone does not zoom on it. */
const TOUCH = "text-base min-h-11";

type ControlProps = {
  id: string;
  disabled?: boolean;
  "aria-required"?: boolean;
  "aria-invalid"?: boolean;
  "aria-describedby"?: string;
};

function GrowingText({
  value,
  onText,
  ...control
}: ControlProps & { value: string; onText: (text: string) => void }) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const area = ref.current;
    if (!area) return;
    area.style.height = "auto";
    if (area.scrollHeight > 0) area.style.height = `${area.scrollHeight}px`;
  }, [value]);
  return (
    <Textarea
      {...control}
      ref={ref}
      className={TOUCH}
      rows={3}
      value={value}
      onChange={(event) => onText(event.target.value)}
    />
  );
}

/**
 * A number or an amount. It keeps the text as typed ("12." on the way to "12.5") and gives the caller a
 * number when the text is one, else the text itself, for `fieldErrors` to refuse.
 */
function NumberText({
  value,
  whole,
  locale,
  onValue,
  ...control
}: ControlProps & {
  value: unknown;
  whole: boolean;
  locale: AppLanguage;
  onValue: (value: number | string) => void;
}) {
  const written = (given: unknown): string => {
    if (empty(given)) return "";
    const text = String(given);
    return typeof given === "number" && locale === "fr"
      ? text.replace(".", ",")
      : text;
  };
  const parsed = (text: string) =>
    text.trim() === "" ? "" : (readNumber(text, locale) ?? text);
  const [text, setText] = useState(() => written(value));
  const [seen, setSeen] = useState(value);
  // A value set from outside (a dictation, a draft read back) replaces the text; our own does not.
  if (!Object.is(value, seen)) {
    setSeen(value);
    if (!Object.is(parsed(text), value ?? "")) setText(written(value));
  }
  return (
    <Input
      {...control}
      type="text"
      inputMode={whole ? "numeric" : "decimal"}
      className={TOUCH}
      value={text}
      onChange={(event) => {
        setText(event.target.value);
        onValue(parsed(event.target.value));
      }}
    />
  );
}

const TEXT_TYPES: Record<string, string> = {
  date: "date",
  email: "email",
  phone: "tel",
};

export function AppFields({
  schema,
  values,
  onChange,
  errors = {},
  disabled,
  currency,
  long = [],
  after,
}: {
  /** A JSON Schema of an object, as `AppStartForm.form` and `AppChoice.form` carry one. */
  schema: Schema;
  values: AppFieldValues;
  onChange: (values: AppFieldValues) => void;
  errors?: AppFieldErrors;
  disabled?: boolean;
  /** Written beside an amount (`format: "money"`). */
  currency?: string;
  /** Texts to draw as long ones, beside those of `format: "multiline"`: a dictated note, a draft. */
  long?: string[];
  /** What a story puts right under one field, such as a microphone. */
  after?: (name: string) => ReactNode;
}) {
  const { t, locale } = useAppMessages();
  const prefix = useId();
  const set = (name: string, value: unknown) => {
    const next = { ...values };
    if (value === "" || value === undefined) delete next[name];
    else next[name] = value;
    onChange(next);
  };

  return (
    <div className="flex flex-col gap-4">
      {fieldNames(schema).map((name) => {
        const field = spec(schema, name);
        const id = `${prefix}-${name}`;
        const value = values[name];
        const title = words(field.title) ?? name;
        const hint = words(field.description);
        const error = errors[name];
        const control: ControlProps = {
          id,
          disabled,
          "aria-required": required(schema, name) || undefined,
          "aria-invalid": error ? true : undefined,
          "aria-describedby":
            [hint && `${id}-hint`, error && `${id}-error`]
              .filter(Boolean)
              .join(" ") || undefined,
        };
        const format = words(field.format) ?? "";
        const choices = choicesOf(field);
        const yesNo = types(field).includes("boolean");
        const label = (
          // A label is a plugin's text: its own direction, and it breaks anywhere.
          <label
            htmlFor={id}
            className={cn(
              "block min-w-0 text-sm font-medium text-ink [overflow-wrap:anywhere]",
              yesNo && "flex min-h-11 items-center",
            )}
          >
            <bdi>{title}</bdi>
          </label>
        );
        const below = (
          <>
            {hint && (
              <p id={`${id}-hint`} className="text-xs text-ink-muted [overflow-wrap:anywhere]">
                <bdi>{hint}</bdi>
              </p>
            )}
            {error && (
              <p id={`${id}-error`} className="text-sm text-danger-text">
                {error}
              </p>
            )}
            {after?.(name)}
          </>
        );

        let input: ReactNode;
        if (yesNo) {
          return (
            <div key={name} className="flex min-w-0 flex-col gap-1">
              <div className="flex items-center gap-3">
                <input
                  {...control}
                  type="checkbox"
                  className="size-6 shrink-0 accent-primary"
                  checked={value === true}
                  onChange={(event) => set(name, event.target.checked)}
                />
                {label}
              </div>
              {below}
            </div>
          );
        } else if (choices) {
          input = (
            <Select
              {...control}
              className={TOUCH}
              value={choices
                .flatMap((c, index) => (c.value === value ? [String(index)] : []))
                .join("")}
              onChange={(event) => {
                const picked = event.target.value;
                set(name, picked === "" ? undefined : choices[Number(picked)]?.value);
              }}
            >
              <option value="">{t("appsFields.choose")}</option>
              {choices.map((choice, index) => (
                <option key={index} value={String(index)}>
                  {choice.label}
                </option>
              ))}
            </Select>
          );
        } else if (isNumber(field)) {
          input = (
            <div className="flex items-center gap-2">
              <NumberText
                {...control}
                value={value}
                whole={types(field).includes("integer")}
                locale={locale}
                onValue={(next) => set(name, next)}
              />
              {format === "money" && currency && (
                <span className="text-sm text-ink-muted">{currency}</span>
              )}
            </div>
          );
        } else if (format === "multiline" || long.includes(name)) {
          input = (
            <GrowingText
              {...control}
              value={empty(value) ? "" : String(value)}
              onText={(text) => set(name, text)}
            />
          );
        } else {
          input = (
            <Input
              {...control}
              type={TEXT_TYPES[format] ?? "text"}
              className={TOUCH}
              value={empty(value) ? "" : String(value)}
              onChange={(event) => set(name, event.target.value)}
            />
          );
        }
        return (
          <div key={name} className="flex min-w-0 flex-col gap-1">
            {label}
            {input}
            {below}
          </div>
        );
      })}
    </div>
  );
}

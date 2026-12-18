// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ArtifactRecipeParams } from "@tranibor/contracts/api";
import type { RecipeParameters } from "@tranibor/contracts/schemas";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Button, Input, LEGENDE, Select, Textarea } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

/** The most rows a table holds, and the most columns (ADR 0334 §5): `tranibor_core.recipe_parameters`. */
export const MAX_ROWS = 200;
export const MAX_COLUMNS = 8;

type Values = Record<string, unknown>;
type Row = Record<string, unknown>;
/** One property of the form, as the contract's union reads it: scalar, list of strings or table. */
type Spec = {
  type?: string;
  format?: string;
  enum?: string[];
  title?: string;
  description?: string;
  maxLength?: number;
  minimum?: number;
  maximum?: number;
  maxItems?: number;
  items?: Spec & { properties?: Record<string, Spec>; required?: string[] };
  options_from?: { connector: string; operation: string };
};

/** What a parameter is: a table (rows of columns), a list of strings, or one scalar of its kind. */
export function kindOf(spec: Spec): "table" | "list" | "enum" | "date" | "boolean" | "number" | "integer" | "string" {
  if (spec.type === "array") return spec.items?.type === "object" ? "table" : "list";
  if (spec.enum) return "enum";
  if (spec.format === "date") return "date";
  if (spec.type === "boolean" || spec.type === "number" || spec.type === "integer") return spec.type;
  return "string";
}

/** The most rows (or values) a table (or a list) holds: its `maxItems`, never past `MAX_ROWS`. */
export function maxRows(spec: Spec): number {
  return Math.min(spec.maxItems ?? MAX_ROWS, MAX_ROWS);
}

/** A scalar as typed, back to the value the form declares: a number for a number, nothing for an empty text. */
function typed(spec: Spec, raw: string): unknown {
  if (raw === "") return undefined;
  const kind = kindOf(spec);
  if (kind === "number" || kind === "integer") {
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : raw;
  }
  return raw;
}

/** The values without what has none: an empty field is no value, as the API reads it (`null` is refused). */
function withoutEmpty<T extends Record<string, unknown>>(values: T): T {
  return Object.fromEntries(Object.entries(values).filter(([, value]) => value !== undefined && value !== "")) as T;
}

/**
 * The form of an artifact's recipe (S102-05, ADR 0334 §5), on the artifact's page of its owner: each parameter its
 * script reads in `params.json`, a table as an editable grid (rows added and removed, at most 200), a column whose
 * `options_from` names a read as a choice among the values that read gives, called as the owner. Saving sends the
 * values alone: the script, its digest and every version stay as they are, and no model is called. An artifact
 * without a recipe, or a recipe without parameters, draws nothing.
 */
export function RecipeParams({ artifact }: { artifact: string }) {
  const read = useQuery({
    queryKey: ["artifact-recipe-params", artifact],
    queryFn: () => assistantsApi.artifactRecipeParams(artifact),
    retry: false,
  });
  if (!read.data?.parameters) return null;
  return <RecipeForm key={`${read.data.version}`} artifact={artifact} form={read.data} />;
}

function RecipeForm({ artifact, form }: { artifact: string; form: ArtifactRecipeParams }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const parameters = form.parameters as RecipeParameters;
  const [values, setValues] = useState<Values>(() => ({ ...form.params }));
  const [saved, setSaved] = useState(false);
  const save = useMutation({
    mutationFn: () => {
      const cleaned: Values = {};
      for (const [name, value] of Object.entries(values)) {
        if (Array.isArray(value)) cleaned[name] = value.map((row) => (row && typeof row === "object" ? withoutEmpty(row as Row) : row));
        else if (value !== undefined && value !== "") cleaned[name] = value;
      }
      return assistantsApi.setArtifactRecipeParams(artifact, { params: cleaned });
    },
    onSuccess: (answer) => {
      client.setQueryData(["artifact-recipe-params", artifact], answer);
      setSaved(true);
    },
  });
  const change = (name: string, value: unknown) => {
    setSaved(false);
    setValues((before) => {
      const next = { ...before };
      if (value === undefined) delete next[name];
      else next[name] = value;
      return next;
    });
  };
  const required = new Set(parameters.required ?? []);
  return (
    <section aria-label={t("shell.artifacts.params.title")} data-testid="recipe-params" className="space-y-4 rounded-md border border-line bg-surface p-4">
      <div className="space-y-1">
        <h2 className="text-sm font-semibold text-ink">{t("shell.artifacts.params.title")}</h2>
        <p className="text-xs text-ink-muted">{t("shell.artifacts.params.lead")}</p>
      </div>
      {Object.entries(parameters.properties).map(([name, raw]) => {
        const spec = raw as Spec;
        const kind = kindOf(spec);
        const label = spec.title ?? name;
        if (kind === "table") {
          return <TableGrid key={name} artifact={artifact} name={name} label={label} spec={spec} rows={(values[name] as Row[] | undefined) ?? []} onChange={(rows) => change(name, rows)} />;
        }
        return <ScalarOrList key={name} name={name} label={label} spec={spec} required={required.has(name)} value={values[name]} onChange={(value) => change(name, value)} />;
      })}
      {save.error && (
        <p role="alert" className="text-xs text-danger-text">
          {save.error instanceof ApiError ? save.error.message : String(save.error)}
        </p>
      )}
      {saved && !save.isPending && <p className="text-xs text-ink-muted">{t("shell.artifacts.params.saved")}</p>}
      <Button tone="primary" size="sm" disabled={save.isPending} onClick={() => save.mutate()}>
        {save.isPending ? t("shell.artifacts.params.saving") : t("shell.artifacts.params.save")}
      </Button>
    </section>
  );
}

function ScalarOrList({
  name,
  label,
  spec,
  required,
  value,
  onChange,
}: {
  name: string;
  label: string;
  spec: Spec;
  required: boolean;
  value: unknown;
  onChange: (value: unknown) => void;
}) {
  const { t } = useMessages();
  const id = useId();
  const kind = kindOf(spec);
  const hint = kind === "list" ? t("shell.artifacts.params.listHint", { n: maxRows(spec) }) : spec.description;
  return (
    <div className="space-y-1.5" data-testid={`param-${name}`}>
      <label htmlFor={id} className={LEGENDE}>
        {label}
        {required && <span className="ml-1 text-ink-subtle">({t("shell.artifacts.params.required")})</span>}
      </label>
      {kind === "list" ? (
        <Textarea
          id={id}
          value={Array.isArray(value) ? value.join("\n") : ""}
          onChange={(event) => {
            const lines = event.target.value.split("\n");
            onChange(lines.length === 1 && lines[0] === "" ? undefined : lines.slice(0, maxRows(spec)));
          }}
        />
      ) : (
        <Cell id={id} spec={spec} required={required} value={value} onChange={onChange} label={label} />
      )}
      {hint && <p className="text-xs text-ink-muted">{hint}</p>}
    </div>
  );
}

/** One scalar's control: a checkbox, a choice, a date, a number or a text. */
function Cell({
  id,
  spec,
  required,
  value,
  onChange,
  label,
  options,
}: {
  id?: string;
  spec: Spec;
  required: boolean;
  value: unknown;
  onChange: (value: unknown) => void;
  label: string;
  /** The values a read offers (`options_from`): a choice among them. */
  options?: { value: string; label: string }[];
}) {
  const { t } = useMessages();
  const kind = kindOf(spec);
  if (kind === "boolean") {
    return (
      <span className="inline-flex items-center gap-2 text-sm">
        <input id={id} type="checkbox" aria-label={label} checked={value === true} onChange={(event) => onChange(event.target.checked)} />
        {t("shell.artifacts.params.yes")}
      </span>
    );
  }
  const choices = options ?? (kind === "enum" ? (spec.enum ?? []).map((choice) => ({ value: choice, label: choice })) : undefined);
  if (choices) {
    const current = typeof value === "string" ? value : "";
    // A value kept from before that the read no longer gives stays offered: nothing is lost by opening the form.
    const listed = current && !choices.some((choice) => choice.value === current) ? [{ value: current, label: current }, ...choices] : choices;
    return (
      <Select id={id} aria-label={label} value={current} onChange={(event) => onChange(event.target.value || undefined)}>
        <option value="">{required ? t("shell.artifacts.params.options") : t("shell.artifacts.params.none")}</option>
        {listed.map((choice) => (
          <option key={choice.value} value={choice.value}>
            {choice.label}
          </option>
        ))}
      </Select>
    );
  }
  const type = kind === "date" ? "date" : kind === "number" || kind === "integer" ? "number" : "text";
  return (
    <Input
      id={id}
      aria-label={label}
      type={type}
      required={required}
      maxLength={spec.maxLength}
      min={spec.minimum}
      max={spec.maximum}
      step={kind === "integer" ? 1 : kind === "number" ? "any" : undefined}
      value={value === undefined || value === null ? "" : String(value)}
      onChange={(event) => onChange(typed(spec, event.target.value))}
    />
  );
}

/** A table as an editable grid: one row per value, a column per declared property, rows added and removed. */
function TableGrid({
  artifact,
  name,
  label,
  spec,
  rows,
  onChange,
}: {
  artifact: string;
  name: string;
  label: string;
  spec: Spec;
  rows: Row[];
  onChange: (rows: Row[]) => void;
}) {
  const { t } = useMessages();
  const columns = Object.entries(spec.items?.properties ?? {}).slice(0, MAX_COLUMNS);
  const required = new Set(spec.items?.required ?? []);
  const most = maxRows(spec);
  const setCell = (index: number, column: string, value: unknown) => {
    onChange(rows.map((row, at) => (at === index ? withoutEmpty({ ...row, [column]: value }) : row)));
  };
  return (
    <fieldset className="space-y-2" data-testid={`param-${name}`}>
      <legend className={LEGENDE}>{label}</legend>
      {spec.description && <p className="text-xs text-ink-muted">{spec.description}</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr>
              {columns.map(([column, columnSpec]) => (
                <th key={column} scope="col" className="px-1 py-1 text-left text-xs font-medium text-ink-muted">
                  {columnSpec.title ?? column}
                  {required.has(column) && <span className="ml-1 text-ink-subtle">*</span>}
                </th>
              ))}
              <th scope="col" className="sr-only">
                {t("shell.artifacts.params.removeRow", { n: "" })}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index} data-testid={`row-${name}-${index + 1}`}>
                {columns.map(([column, columnSpec]) => (
                  <td key={column} className="px-1 py-1 align-top">
                    {columnSpec.options_from ? (
                      <OfferedCell
                        artifact={artifact}
                        parameter={name}
                        column={column}
                        spec={columnSpec}
                        required={required.has(column)}
                        value={row[column]}
                        onChange={(value) => setCell(index, column, value)}
                        label={`${columnSpec.title ?? column} ${index + 1}`}
                      />
                    ) : (
                      <Cell spec={columnSpec} required={required.has(column)} value={row[column]} onChange={(value) => setCell(index, column, value)} label={`${columnSpec.title ?? column} ${index + 1}`} />
                    )}
                  </td>
                ))}
                <td className="px-1 py-1 align-top">
                  <Button size="sm" aria-label={t("shell.artifacts.params.removeRow", { n: index + 1 })} onClick={() => onChange(rows.filter((_, at) => at !== index))}>
                    ×
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && <p className="text-xs text-ink-muted">{t("shell.artifacts.params.noRows")}</p>}
      <div className="flex items-center gap-3">
        <Button size="sm" disabled={rows.length >= most} onClick={() => onChange([...rows, {}])}>
          {t("shell.artifacts.params.addRow")}
        </Button>
        <span className="text-xs text-ink-muted">{t("shell.artifacts.params.rows", { n: rows.length, max: most })}</span>
      </div>
    </fieldset>
  );
}

/** A column whose values a read offers: the read is the server's to call, as the owner; a choice among its values. */
function OfferedCell({
  artifact,
  parameter,
  column,
  ...cell
}: {
  artifact: string;
  parameter: string;
  column: string;
  spec: Spec;
  required: boolean;
  value: unknown;
  onChange: (value: unknown) => void;
  label: string;
}) {
  const { t } = useMessages();
  const offered = useQuery({
    queryKey: ["artifact-recipe-options", artifact, parameter, column],
    queryFn: () => assistantsApi.artifactRecipeOptions(artifact, parameter, column),
    retry: false,
    staleTime: 60_000,
  });
  if (offered.isPending) return <p className="text-xs text-ink-muted">{t("shell.artifacts.params.optionsLoading")}</p>;
  if (offered.error) {
    // The values could not be read: the person types the value, and is told why.
    return (
      <div className="space-y-1">
        <Cell {...cell} />
        <p className="text-xs text-ink-muted">{t("shell.artifacts.params.optionsUnavailable", { reason: offered.error instanceof ApiError ? offered.error.message : String(offered.error) })}</p>
      </div>
    );
  }
  return <Cell {...cell} options={offered.data.options} />;
}

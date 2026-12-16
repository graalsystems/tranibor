// SPDX-License-Identifier: Apache-2.0
"use client";

import { Button, Input, Select, Textarea } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { KINDS, emptyRow, objectOf, type Kind, type Problem, type Row } from "@/lib/object-fields";

const KIND: Record<Kind, MessageKey> = {
  text: "partsB.objectFields.kind.text",
  number: "partsB.objectFields.kind.number",
  boolean: "partsB.objectFields.kind.boolean",
  list: "partsB.objectFields.kind.list",
  json: "partsB.objectFields.kind.json",
};
const PROBLEM: Record<Problem, MessageKey> = {
  name: "partsB.objectFields.problem.name",
  twice: "partsB.objectFields.problem.twice",
  number: "partsB.objectFields.problem.number",
  json: "partsB.objectFields.problem.json",
};

/**
 * A JSON object written as rows, a name and a value each, instead of as JSON. What is nested deeper than a list of
 * texts keeps its own row, as it is written. `objectOf` (`lib/object-fields.ts`) reads the rows back.
 */
export function ObjectFields({
  label,
  rows,
  onChange,
}: {
  label: string;
  rows: Row[];
  onChange: (rows: Row[]) => void;
}) {
  const { t } = useMessages();
  const read = objectOf(rows);
  const problems = "problems" in read ? read.problems : {};
  const set = (row: Row, change: Partial<Row>) =>
    onChange(rows.map((r) => (r.id === row.id ? { ...r, ...change } : r)));
  return (
    <fieldset className="min-w-0 space-y-2" data-testid="object-fields">
      <legend className="text-xs text-ink-muted">{label}</legend>
      {rows.map((row, index) => {
        const problem = problems[row.id];
        const of = row.name.trim() || String(index + 1);
        const value = {
          "aria-label": t("partsB.objectFields.valueOf", { name: of }),
          "aria-invalid": problem && problem !== "name" && problem !== "twice" ? true : undefined,
          "aria-describedby": problem ? `object-row-${row.id}` : undefined,
        };
        return (
          <div key={row.id} className="space-y-1">
            <div className="flex flex-wrap items-start gap-2">
              <Input
                className="w-40"
                aria-label={t("partsB.objectFields.nameOf", { n: index + 1 })}
                aria-invalid={problem === "name" || problem === "twice" ? true : undefined}
                placeholder={t("partsB.objectFields.name")}
                value={row.name}
                onChange={(e) => set(row, { name: e.target.value })}
              />
              <Select
                className="w-auto"
                aria-label={t("partsB.objectFields.kindOf", { name: of })}
                value={row.kind}
                onChange={(e) => {
                  const kind = e.target.value as Kind;
                  set(row, { kind, text: kind === "boolean" ? String(row.text === "true") : row.text });
                }}
              >
                {KINDS.map((kind) => (
                  <option key={kind} value={kind}>
                    {t(KIND[kind])}
                  </option>
                ))}
              </Select>
              {row.kind === "boolean" ? (
                <Select
                  className="w-auto"
                  {...value}
                  value={row.text === "true" ? "true" : "false"}
                  onChange={(e) => set(row, { text: e.target.value })}
                >
                  <option value="true">{t("partsB.objectFields.yes")}</option>
                  <option value="false">{t("partsB.objectFields.no")}</option>
                </Select>
              ) : row.kind === "number" ? (
                <Input
                  className="w-40"
                  inputMode="decimal"
                  {...value}
                  value={row.text}
                  onChange={(e) => set(row, { text: e.target.value })}
                />
              ) : (
                <Textarea
                  className={`min-w-40 flex-1 ${row.kind === "json" ? "font-mono text-xs" : ""}`}
                  rows={Math.min(6, Math.max(row.kind === "list" ? 2 : 1, row.text.split("\n").length))}
                  placeholder={row.kind === "list" ? t("partsB.objectFields.onePerLine") : undefined}
                  {...value}
                  value={row.text}
                  onChange={(e) => set(row, { text: e.target.value })}
                />
              )}
              <Button
                size="sm"
                aria-label={t("partsB.objectFields.removeNamed", { name: of })}
                onClick={() => onChange(rows.filter((r) => r.id !== row.id))}
              >
                {t("partsB.objectFields.remove")}
              </Button>
            </div>
            {problem && (
              <p id={`object-row-${row.id}`} className="text-xs text-danger-text">
                {t(PROBLEM[problem])}
              </p>
            )}
          </div>
        );
      })}
      <Button size="sm" onClick={() => onChange([...rows, emptyRow()])}>
        {t("partsB.objectFields.add")}
      </Button>
    </fieldset>
  );
}

/** The same object, read: its names and its values. A nested value is shown as it is written. */
export function ObjectView({ value }: { value: Record<string, unknown> }) {
  const { t } = useMessages();
  const entries = Object.entries(value);
  if (entries.length === 0) return <p className="text-xs text-ink-muted">{t("partsB.objectFields.empty")}</p>;
  const said = (v: unknown) => {
    if (typeof v === "boolean") return t(v ? "partsB.objectFields.yes" : "partsB.objectFields.no");
    if (typeof v === "string" || typeof v === "number") return String(v);
    if (Array.isArray(v) && v.length > 0 && v.every((i) => typeof i === "string")) return v.join(", ");
    return <code className="text-xs">{JSON.stringify(v)}</code>;
  };
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm" data-testid="object-view">
      {entries.map(([name, v]) => (
        <div key={name} className="contents">
          <dt className="text-ink-muted" data-verbatim>{name}</dt>
          <dd className="break-words whitespace-pre-wrap" data-verbatim>{said(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

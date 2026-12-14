// SPDX-License-Identifier: Apache-2.0
"use client";

import { Button, Input, Select } from "@/components/ui";
import {
  FIELD_NAME,
  type FieldRow,
  type FieldType,
} from "@/components/workflows/fields-schema";
import { useMessages, type MessageKey } from "@/lib/i18n";

const TYPES: { value: FieldType; label: MessageKey }[] = [
  { value: "string", label: "workflow.fields.typeText" },
  { value: "number", label: "workflow.fields.typeNumber" },
  { value: "integer", label: "workflow.fields.typeInteger" },
  { value: "boolean", label: "workflow.fields.typeBoolean" },
  { value: "date", label: "workflow.fields.typeDate" },
];

/** Rows of fields — name, label, type, required — with a field this editor cannot describe kept as written. */
export function FieldsEditor({
  rows,
  onChange,
  label,
}: {
  rows: FieldRow[];
  onChange: (rows: FieldRow[]) => void;
  label: string;
}) {
  const { t } = useMessages();
  const update = (i: number, change: Partial<FieldRow>) =>
    onChange(rows.map((r, j) => (j === i ? { ...r, ...change } : r)));
  return (
    <fieldset className="space-y-2">
      <legend className="text-xs text-ink-muted">{label}</legend>
      {rows.map((row, i) => (
        <div
          key={i}
          className="grid grid-cols-[1fr_1fr_auto_auto_auto] items-end gap-2"
          data-testid="field-row"
        >
          <Input
            aria-label={t("workflow.fields.name", { n: i + 1 })}
            value={row.name}
            onChange={(e) => update(i, { name: e.target.value })}
            readOnly={!!row.kept}
          />
          <Input
            aria-label={t("workflow.fields.label", { n: i + 1 })}
            value={row.title}
            onChange={(e) => update(i, { title: e.target.value })}
            disabled={!!row.kept}
          />
          {row.kept ? (
            <span className="text-xs text-ink-muted">
              {t("workflow.fields.kept")}
            </span>
          ) : (
            <Select
              aria-label={t("workflow.fields.type", { n: i + 1 })}
              value={row.type}
              onChange={(e) => update(i, { type: e.target.value as FieldType })}
            >
              {TYPES.map((type) => (
                <option key={type.value} value={type.value}>
                  {t(type.label)}
                </option>
              ))}
            </Select>
          )}
          <label className="flex items-center gap-1 text-xs">
            <input
              type="checkbox"
              checked={row.required}
              onChange={(e) => update(i, { required: e.target.checked })}
            />
            {t("workflow.fields.required")}
          </label>
          <button
            type="button"
            className="text-xs text-ink-muted underline hover:text-danger-text"
            aria-label={t("workflow.fields.removeLabel", {
              name: row.name || i + 1,
            })}
            onClick={() => onChange(rows.filter((_, j) => j !== i))}
          >
            {t("workflow.fields.remove")}
          </button>
          {row.name && !FIELD_NAME.test(row.name) && (
            <p className="col-span-5 text-xs text-warn">
              {t("workflow.fields.nameRule")}
            </p>
          )}
        </div>
      ))}
      <Button
        size="sm"
        onClick={() =>
          onChange([
            ...rows,
            { name: "", title: "", type: "string", required: false },
          ])
        }
      >
        {t("workflow.fields.add")}
      </Button>
    </fieldset>
  );
}

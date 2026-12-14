// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useState } from "react";
import { Button, ErrorNote, Input, Select, Textarea } from "@/components/ui";
import {
  fieldsFromSchema,
  valuesForApi,
  type Field,
} from "@/components/workflows/fields";
import { AttachmentsField } from "@/components/workflows/attachments-field";
import { useWorkflow } from "@/components/workflows/use-workflow";
import { api } from "@/lib/api";
import { attachmentRule } from "@/lib/attachments";
import { useMessages } from "@/lib/i18n";
import type { TrackerInfo } from "@/lib/tracker";
import type { WorkItemDto } from "@/lib/types";

/**
 * File a work item: its workflow, the inputs that workflow declares (`metadata.inputs`), a title, a
 * description, a size and an optional budget. With an external tracker the platform creates the issue
 * there first and records the work item under its key (ADR 0059); the API validates the fields.
 */
export function NewWorkItemForm({
  slug,
  workflows,
  initial,
  tracker,
  onDone,
}: {
  slug: string;
  workflows: string[];
  initial: string;
  tracker: TrackerInfo;
  onDone: (item: WorkItemDto) => void;
}) {
  const { t } = useMessages();
  const [picked, setWorkflow] = useState(initial);
  // The board can open this form before its list of workflows has loaded: `initial` is then empty and
  // the list too. A choice frozen at that moment would read no definition, so no field and no file
  // control. Until the person picks a workflow the list holds, the choice follows the props.
  const workflow =
    picked && (workflows.length === 0 || workflows.includes(picked))
      ? picked
      : initial || workflows[0] || "";
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [size, setSize] = useState<"S" | "M" | "L" | "XL" | "">("");
  const [budget, setBudget] = useState("");
  const [start, setStart] = useState(true);
  const [entered, setEntered] = useState<Record<string, string | boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [handed, setHanded] = useState<File[]>([]);
  // Once the work item exists, a failure after it keeps it here: nothing is created twice or retried silently.
  const [created, setCreated] = useState<WorkItemDto | null>(null);
  const [attached, setAttached] = useState(false);
  const { definition } = useWorkflow(slug, workflow);
  const rule = attachmentRule(definition.data?.json?.metadata);
  const fields = fieldsFromSchema(
    definition.data?.json?.metadata?.inputs as
      | Record<string, unknown>
      | undefined,
  );

  async function file() {
    setBusy(true);
    setError(null);
    try {
      let item = created;
      if (!item) {
        item = await api.createWorkItem(slug, {
          title,
          body,
          size: size || null,
          // A workflow that takes files is filed first, given them, then started (ADR 0201 §7).
          start: rule ? false : start,
          workflow: workflow || null,
          fields: valuesForApi(fields, entered),
          budget_usd: budget ? Number(budget) : null,
        });
        setCreated(item);
      }
      if (rule) {
        if (!attached && handed.length > 0) {
          await api.attachWorkItemFiles(item.id, handed);
          setAttached(true);
        }
        if (start) await api.action(item.id, "mark_agent_ready");
      }
      onDone(item);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("workflow.newItem.refused"),
      );
      setBusy(false);
    }
  }

  return (
    <form
      className="space-y-3 text-sm"
      onSubmit={(event) => {
        event.preventDefault();
        void file();
      }}
    >
      <p className="text-ink-muted" data-testid="tracker-notice">
        {tracker.external
          ? tracker.where
            ? t("workflow.newItem.externalWhere", {
                tracker: tracker.type,
                where: tracker.where,
              })
            : t("workflow.newItem.external", { tracker: tracker.type })
          : t("workflow.newItem.internal")}
      </p>
      <label className="block space-y-1">
        <span className="text-ink-muted">{t("workflow.newItem.workflow")}</span>
        <Select
          aria-label={t("workflow.newItem.workflow")}
          value={workflow}
          disabled={workflows.length <= 1 || created !== null}
          onChange={(event) => {
            setWorkflow(event.target.value);
            setEntered({});
            setHanded([]);
          }}
          className="w-full"
        >
          {(workflows.length ? workflows : [initial]).map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </Select>
      </label>
      {fields.length > 0 && (
        <fieldset className="grid gap-2" data-testid="request-fields">
          <legend className="sr-only">{t("workflow.newItem.fields")}</legend>
          {fields.map((field) => (
            <InputField
              key={field.name}
              field={field}
              value={entered[field.name]}
              onChange={(value) =>
                setEntered((before) => ({ ...before, [field.name]: value }))
              }
            />
          ))}
        </fieldset>
      )}
      {rule && (
        <AttachmentsField
          rule={rule}
          files={handed}
          onChange={setHanded}
          disabled={busy || attached}
        />
      )}
      <Input
        aria-label={t("workflow.newItem.title")}
        value={title}
        onChange={(event) => setTitle(event.target.value)}
        placeholder={t("workflow.newItem.titlePlaceholder")}
        className="w-full"
      />
      <Textarea
        aria-label={t("workflow.newItem.description")}
        value={body}
        onChange={(event) => setBody(event.target.value)}
        rows={5}
        placeholder={t("workflow.newItem.descriptionPlaceholder")}
        className="w-full"
      />
      <div className="flex flex-wrap items-center gap-2">
        <Select
          aria-label={t("workflow.newItem.size")}
          value={size}
          onChange={(event) => setSize(event.target.value as typeof size)}
          className="w-auto"
        >
          <option value="">{t("workflow.newItem.sizeEmpty")}</option>
          {["S", "M", "L", "XL"].map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
        <Input
          aria-label={t("workflow.newItem.budget")}
          type="number"
          min="0.01"
          step="0.01"
          value={budget}
          onChange={(event) => setBudget(event.target.value)}
          placeholder={t("workflow.newItem.budgetPlaceholder")}
          className="w-36"
        />
      </div>
      <p className="text-xs text-ink-muted">
        {t("workflow.newItem.budgetNote")}
      </p>
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={start}
          onChange={(event) => setStart(event.target.checked)}
        />
        {t("workflow.newItem.startNow")}
      </label>
      <Button
        tone="primary"
        size="sm"
        type="submit"
        disabled={busy || !title || (rule !== null && handed.length < rule.min)}
      >
        {created
          ? t("workflow.newItem.sendRest")
          : t("workflow.newItem.create")}
      </Button>
      {error && <ErrorNote>{error}</ErrorNote>}
      {error && created && (
        <p className="text-xs" data-testid="created-link">
          {t("workflow.newItem.exists")}{" "}
          <Link
            className="text-primary-text underline"
            href={`/p/${slug}/items/${encodeURIComponent(created.id)}`}
          >
            {t("workflow.newItem.open", { key: created.tracker_key })}
          </Link>
        </p>
      )}
    </form>
  );
}

/** One input of the work item, as the control its type calls for. */
function InputField({
  field,
  value,
  onChange,
}: {
  field: Field;
  value: string | boolean | undefined;
  onChange: (value: string | boolean) => void;
}) {
  const { t } = useMessages();
  const label = field.required
    ? t("workflow.newItem.required", { label: field.label })
    : field.label;
  if (field.control === "boolean") {
    return (
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={Boolean(value)}
          onChange={(event) => onChange(event.target.checked)}
        />
        {label}
      </label>
    );
  }
  if (field.control === "choice") {
    return (
      <Select
        aria-label={label}
        value={String(value ?? "")}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">{label}</option>
        {field.choices?.map((choice) => (
          <option key={choice} value={choice}>
            {choice}
          </option>
        ))}
      </Select>
    );
  }
  const type =
    field.control === "date"
      ? "date"
      : field.control === "number" || field.control === "integer"
        ? "number"
        : "text";
  return (
    <Input
      aria-label={label}
      title={field.hint}
      type={type}
      required={field.required}
      value={String(value ?? "")}
      placeholder={
        field.control === "list"
          ? t("workflow.newItem.list", { label: field.label })
          : field.label
      }
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

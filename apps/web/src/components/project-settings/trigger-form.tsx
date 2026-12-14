// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Combobox, MultiCombobox, type ComboboxOption } from "@/components/pickers/combobox";
import { MemberPicker } from "@/components/pickers/directory";
import { Alert, Button, Disclosure, ErrorNote, Field, Input, Select, Textarea } from "@/components/ui";
import { workflowInputs } from "@/lib/a2a-snippets";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { type ProjectConfigValue, useProjectConfigPatch } from "@/lib/project-config";
import {
  draftOf,
  missingFields,
  parseExample,
  problemsOf,
  renderText,
  startsOf,
  triggerOf,
  valuesOf,
  type TriggerConfig,
  type TriggerDraft,
} from "@/lib/triggers";

/**
 * A trigger, field by field (S56-06, ADR 0113): what it was before was a JSON list to type. The places of the
 * sender's message are JSON pointers; pasting an example of that message (kept in the page, never saved) turns
 * each of them into a choice among its values, and shows the title a call would give.
 */
export function TriggerForm({
  slug,
  org,
  trigger,
  taken,
  onSaved,
  onCancel,
}: {
  slug: string;
  org: string;
  /** The trigger being edited, as the configuration declares it; absent for a new one. */
  trigger?: TriggerConfig;
  /** The names of the project's other triggers: a URL names one. */
  taken: string[];
  onSaved: () => void;
  onCancel: () => void;
}) {
  const { t, locale } = useMessages();
  const [draft, setDraft] = useState<TriggerDraft>(() => draftOf(trigger));
  const [exampleText, setExampleText] = useState("");
  const [tried, setTried] = useState(false);
  const { patch, pending, error } = useProjectConfigPatch(slug);
  const set = (change: Partial<TriggerDraft>) => setDraft((now) => ({ ...now, ...change }));

  const workflows = useQuery({ queryKey: ["workflows", slug, "all"], queryFn: () => api.workflows(slug) });
  const chats = useQuery({
    queryKey: ["project-org-connectors", slug, "chat"],
    queryFn: () => api.projectOrgConnectors(slug, { kind: "chat", limit: 200 }),
  });
  const definition = useQuery({
    queryKey: ["workflow", slug, draft.workflow],
    queryFn: () => api.workflowNamed(slug, draft.workflow),
    enabled: draft.workflow !== "",
  });
  const asked = draft.workflow ? workflowInputs(definition.data) : [];
  const missing = missingFields(
    draft,
    asked.filter((f) => f.required).map((f) => f.name),
  );

  const example = useMemo(() => parseExample(exampleText), [exampleText]);
  const places: ComboboxOption[] = useMemo(
    () => valuesOf(example).map((v) => ({ value: v.pointer, label: v.pointer, detail: v.value.slice(0, 80) })),
    [example],
  );

  const found = problemsOf(draft, taken);
  const problems = tried ? found : {};
  const said = (key: keyof typeof found) => (problems[key] ? t(problems[key]) : undefined);

  // The value in place stays in its list when the API no longer names it.
  const named = (names: string[], current: string) => [...new Set(current ? [...names, current] : names)];
  const workflowNames = named((workflows.data ?? []).map((w) => w.name), draft.workflow);
  const chatNames = named(
    (chats.data?.items ?? []).filter((c) => c.enabled).map((c) => c.name),
    draft.connector,
  );

  function submit() {
    setTried(true);
    if (Object.keys(found).length > 0) return;
    const written = triggerOf(draft, trigger);
    void patch((latest) => {
      const declared = startsOf(latest).triggers ?? [];
      const at = declared.findIndex((d) => d.name === written.name);
      // Someone else changed the list meanwhile: say so rather than drop or double an entry.
      if (trigger && at < 0) throw new Error(t("project.triggers.gone"));
      if (!trigger && at >= 0) throw new Error(t("project.triggers.form.nameTaken"));
      const triggers = trigger ? declared.map((d, i) => (i === at ? written : d)) : [...declared, written];
      return { triggers } as Partial<ProjectConfigValue>;
    }).then((saved) => {
      if (saved) onSaved();
    });
  }

  return (
    <form
      noValidate
      className="space-y-4"
      data-testid="trigger-form"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          label={t("project.triggers.form.name")}
          hint={trigger ? t("project.triggers.form.nameFixed") : t("project.triggers.form.nameHint")}
          error={said("name")}
        >
          {(props) => (
            <Input
              {...props}
              value={draft.name}
              disabled={trigger !== undefined}
              onChange={(e) => set({ name: e.target.value.toLowerCase().replace(/[\s_]+/g, "-") })}
            />
          )}
        </Field>
        <Field label={t("project.triggers.form.workflow")}>
          {(props) => (
            <Select {...props} value={draft.workflow} onChange={(e) => set({ workflow: e.target.value })}>
              <option value="">{t("project.triggers.form.workflowRouted")}</option>
              {workflowNames.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {chatNames.length > 0 && (
          <Field label={t("project.triggers.form.source")} className="sm:col-span-2">
            {(props) => (
              <Select {...props} value={draft.connector} onChange={(e) => set({ connector: e.target.value })}>
                <option value="">{t("project.triggers.form.sourceHttp")}</option>
                {chatNames.map((name) => (
                  <option key={name} value={name}>
                    {t("project.triggers.form.sourceChat", { connector: name })}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        )}
      </div>

      <Disclosure title={t("project.triggers.form.example")} summary={t("project.triggers.form.exampleSummary")}>
        <Field
          label={t("project.triggers.form.exampleLabel")}
          hint={
            example
              ? t("project.triggers.form.exampleFound", { n: places.length })
              : t("project.triggers.form.exampleHint")
          }
          error={exampleText.trim() && !example ? t("project.triggers.payloadMust") : undefined}
        >
          {(props) => (
            <Textarea
              {...props}
              rows={5}
              spellCheck={false}
              className="font-mono"
              value={exampleText}
              onChange={(e) => setExampleText(e.target.value)}
            />
          )}
        </Field>
      </Disclosure>

      <Templated
        label={t("project.triggers.form.title")}
        hint={t("project.triggers.form.titleHint")}
        error={said("title")}
        value={draft.title}
        onChange={(title) => set({ title })}
        places={places}
        example={example}
      />
      <Templated
        multiline
        label={t("project.triggers.form.body")}
        error={said("body")}
        value={draft.body}
        onChange={(body) => set({ body })}
        places={places}
        example={example}
      />
      <Field label={t("project.triggers.form.key")} hint={t("project.triggers.form.keyHint")} error={said("key")}>
        {(props) => (
          <Combobox
            {...props}
            free
            value={draft.key}
            onChange={(key) => set({ key })}
            options={places}
            placeholder="/id"
          />
        )}
      </Field>
      <Field
        label={t("project.triggers.form.labels")}
        hint={t("project.triggers.form.labelsHint", { name: draft.name || "…" })}
        error={said("labels")}
      >
        {(props) => (
          <MultiCombobox {...props} free value={draft.labels} onChange={(labels) => set({ labels })} options={[]} />
        )}
      </Field>

      <Folded
        title={t("project.triggers.form.fields")}
        summary={t("project.triggers.form.fieldsSummary", { n: draft.fields.length })}
        wanted={missing.length > 0 || draft.fields.length > 0}
        error={said("fields")}
      >
        <p className="text-sm text-ink-muted">{t("project.triggers.form.fieldsLead")}</p>
        {missing.length > 0 && (
          <Alert tone="warn">
            {t("project.triggers.form.missing", {
              fields: new Intl.ListFormat(locale, { type: "conjunction" }).format(missing),
            })}
          </Alert>
        )}
        <Rows
          rows={draft.fields}
          onChange={(fields) => set({ fields })}
          empty={{ name: missing[0] ?? "", pointer: "" }}
          add={t("project.triggers.form.addField")}
        >
          {(row, change) => (
            <>
              <Combobox
                free
                aria-label={t("project.triggers.form.fieldName")}
                placeholder={t("project.triggers.form.fieldName")}
                value={row.name}
                onChange={(name) => change({ ...row, name })}
                options={asked.map((f) => ({ value: f.name, label: f.name }))}
              />
              <Combobox
                free
                aria-label={t("project.triggers.form.fieldFrom")}
                placeholder="/issue/id"
                value={row.pointer}
                onChange={(pointer) => change({ ...row, pointer })}
                options={places}
              />
            </>
          )}
        </Rows>
      </Folded>

      <Folded
        title={t("project.triggers.form.when")}
        summary={
          draft.when.length
            ? t("project.triggers.form.whenSummary", { n: draft.when.length })
            : t("project.triggers.form.whenAll")
        }
        wanted={draft.when.length > 0}
        error={said("when")}
      >
        <p className="text-sm text-ink-muted">{t("project.triggers.form.whenLead")}</p>
        <Rows
          rows={draft.when}
          onChange={(when) => set({ when })}
          empty={{ pointer: "", values: [] }}
          add={t("project.triggers.form.addWhen")}
        >
          {(row, change) => (
            <>
              <Combobox
                free
                aria-label={t("project.triggers.form.whenAt")}
                placeholder="/level"
                value={row.pointer}
                onChange={(pointer) => change({ ...row, pointer })}
                options={places}
              />
              <MultiCombobox
                free
                aria-label={t("project.triggers.form.whenIs")}
                placeholder={t("project.triggers.form.whenIs")}
                value={row.values}
                onChange={(values) => change({ ...row, values })}
                options={places
                  .filter((p) => p.value === row.pointer && p.detail)
                  .map((p) => ({ value: p.detail!, label: p.detail! }))}
              />
            </>
          )}
        </Rows>
      </Folded>

      {!draft.connector && (
        <Folded
          title={t("project.triggers.form.more")}
          summary={
            draft.auth === "signature" ? t("project.triggers.form.authSignature") : t("project.triggers.form.authToken")
          }
          wanted={draft.responsible !== "" || draft.auth === "signature"}
          error={said("responsible")}
        >
          <Field label={t("project.triggers.form.auth")} hint={t("project.triggers.form.authHint")}>
            {(props) => (
              <Select
                {...props}
                value={draft.auth}
                onChange={(e) => set({ auth: e.target.value as TriggerDraft["auth"] })}
              >
                <option value="token">{t("project.triggers.form.authToken")}</option>
                <option value="signature">{t("project.triggers.form.authSignature")}</option>
              </Select>
            )}
          </Field>
          <Field
            label={t("project.triggers.form.responsible")}
            hint={t("project.triggers.form.responsibleHint")}
          >
            {(props) => (
              <MemberPicker
                {...props}
                org={org}
                by="email"
                emptyLabel={t("project.triggers.form.nobody")}
                value={draft.responsible}
                onChange={(responsible) => set({ responsible })}
              />
            )}
          </Field>
        </Folded>
      )}

      {error && <ErrorNote>{error}</ErrorNote>}
      {Object.keys(problems).length > 0 && (
        <p role="alert" className="text-sm text-danger-text">
          {t("project.triggers.form.review")}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button onClick={onCancel}>{t("project.triggers.form.cancel")}</Button>
        <Button type="submit" tone="primary" disabled={pending}>
          {t("project.triggers.form.save")}
        </Button>
      </div>
    </form>
  );
}

/** A text that takes `{/place}`: with an example, a list inserts one and the text is shown as a call renders it. */
function Templated({
  label,
  hint,
  error,
  value,
  onChange,
  places,
  example,
  multiline = false,
}: {
  label: string;
  hint?: string;
  error?: string;
  value: string;
  onChange: (value: string) => void;
  places: ComboboxOption[];
  example: Record<string, unknown> | null;
  multiline?: boolean;
}) {
  const { t } = useMessages();
  return (
    <div className="space-y-1.5">
      <Field label={label} hint={hint} error={error}>
        {(props) =>
          multiline ? (
            <Textarea {...props} rows={3} value={value} onChange={(e) => onChange(e.target.value)} />
          ) : (
            <Input {...props} value={value} onChange={(e) => onChange(e.target.value)} />
          )
        }
      </Field>
      {places.length > 0 && (
        <Select
          className="w-auto max-w-full"
          aria-label={t("project.triggers.form.insertIn", { field: label })}
          value=""
          onChange={(e) => {
            const gap = value && !/\s$/.test(value) ? " " : "";
            if (e.target.value) onChange(`${value}${gap}{${e.target.value}}`);
          }}
        >
          <option value="">{t("project.triggers.form.insert")}</option>
          {places.map((place) => (
            <option key={place.value} value={place.value}>
              {place.detail ? `${place.value} — ${place.detail}` : place.value}
            </option>
          ))}
        </Select>
      )}
      {example && value.trim() && (
        <p className="text-xs whitespace-pre-line text-ink-muted">
          {t("project.triggers.form.preview", { text: renderText(value, example) })}
        </p>
      )}
    </div>
  );
}

/** A part of the form that folds: open when it holds something, or when something in it must be corrected. */
function Folded({
  title,
  summary,
  wanted,
  error,
  children,
}: {
  title: string;
  summary: string;
  wanted: boolean;
  error?: string;
  children: ReactNode;
}) {
  const [chosen, setChosen] = useState<boolean | null>(null);
  const open = error !== undefined || (chosen ?? wanted);
  return (
    <Disclosure
      title={title}
      summary={summary}
      open={open}
      // `toggle` also fires when the page itself opened it: only a gesture is a choice.
      onToggle={(now) => now !== open && setChosen(now)}
    >
      {children}
      {error && (
        <p role="alert" className="text-xs text-danger-text">
          {error}
        </p>
      )}
    </Disclosure>
  );
}

/** Lines of two fields, one added and one removed at a time. */
function Rows<Row>({
  rows,
  onChange,
  empty,
  add,
  children,
}: {
  rows: Row[];
  onChange: (rows: Row[]) => void;
  empty: Row;
  add: string;
  children: (row: Row, change: (row: Row) => void) => ReactNode;
}) {
  const { t } = useMessages();
  return (
    <div className="space-y-2">
      {rows.map((row, index) => (
        <div
          key={index}
          role="group"
          aria-label={`${add} ${index + 1}`}
          className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-start gap-2"
        >
          {children(row, (changed) => onChange(rows.map((r, i) => (i === index ? changed : r))))}
          <button
            type="button"
            aria-label={t("project.triggers.form.removeRow", { n: index + 1 })}
            className="grid size-8 place-items-center rounded text-ink-muted hover:text-ink pointer-coarse:size-11"
            onClick={() => onChange(rows.filter((_, i) => i !== index))}
          >
            <X aria-hidden className="size-4" />
          </button>
        </div>
      ))}
      <Button size="sm" onClick={() => onChange([...rows, empty])}>
        {add}
      </Button>
    </div>
  );
}

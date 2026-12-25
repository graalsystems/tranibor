// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  SchemaForm,
  missingFields,
  defaultValues,
  type JsonSchema,
} from "@/components/schema-form";
import { AddressLink } from "@/components/admin/address-link";
import { FormFacts } from "@/components/admin/form-facts";
import { Alert, Badge, Button, Card, ErrorNote, Input } from "@/components/ui";
import { BlocApercu } from "@/components/admin/theme-preview";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { api, ApiError } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { excludingBlocks, formStatus } from "@/lib/identity";
import {
  actionsOf,
  formOf,
  prefillOf,
  sentBy,
  type SectionRow,
} from "@/lib/section-actions";
import { storedName } from "@/lib/stored-names";
import type {
  AdminAction,
  AdminForm,
  AdminSecretOnce,
  AdminSection,
  AdminTable,
} from "@/lib/types";

/**
 * A block's path, filled in: `{org}` by the current organisation, any other `{…}` by the row's key.
 * The manifest says `{id}`; the extension's route may name its parameter differently,
 * the core matched them at start-up.
 */
export function fillPath(path: string, org: string, key?: string): string {
  return path
    .replaceAll("{org}", encodeURIComponent(org))
    .replace(/\{[^}]+\}/g, encodeURIComponent(key ?? ""));
}

/** A section declared by an extension, rendered by the console's blocks (ADR 0032). */
export function SectionRendue({
  section,
  org,
}: {
  section: AdminSection;
  org: string;
}) {
  return (
    <div className="space-y-4" data-testid={`admin-section-${section.id}`}>
      {section.description && (
        <p className="max-w-3xl text-sm text-ink-muted">
          {section.description}
        </p>
      )}
      <SectionBlocks section={section} org={org} />
    </div>
  );
}

/** A section's blocks alone: what a page of the core draws after its own cards (S95-18). */
export function SectionBlocks({
  section,
  org,
}: {
  section: AdminSection;
  org: string;
}) {
  return (
    <div className="space-y-4">
      {section.blocks.map((bloc, index) => {
        if (bloc.kind === "form")
          return (
            <BlocFormulaire
              key={index}
              bloc={bloc}
              blocks={section.blocks}
              org={org}
            />
          );
        if (bloc.kind === "table")
          return (
            <BlocTable
              key={index}
              bloc={bloc}
              org={org}
              href={sectionBlockHref(section.id, index)}
            />
          );
        if (bloc.kind === "preview")
          return <BlocApercu key={index} bloc={bloc} org={org} />;
        if (bloc.kind === "secret_once")
          return <BlocSecret key={index} bloc={bloc} org={org} />;
        return (
          <Card key={index} title={bloc.label}>
            {bloc.description && (
              <p className="mb-3 text-sm text-ink-muted">{bloc.description}</p>
            )}
            <BoutonDAction action={bloc} org={org} />
          </Card>
        );
      })}
    </div>
  );
}

/** What a form block's route reads (one query per route: the page's other readers share it). */
export function useFormRead(bloc: AdminForm, org: string) {
  return useQuery(formReadQuery(bloc, org));
}

function formReadQuery(bloc: AdminForm, org: string) {
  return {
    queryKey: ["admin-form", org, bloc.read],
    queryFn: () =>
      api.sectionCall<Record<string, unknown>>("GET", fillPath(bloc.read, org)),
  };
}

/**
 * The titles of the forms `bloc` excludes (#2956) that are set up now. It reads the siblings under the
 * query keys their own cards use, so no request is added. The write route stays the judge: a read that
 * failed says nothing here.
 */
export function useExcludedBy(
  bloc: AdminForm,
  blocks: AdminSection["blocks"],
  org: string,
): string[] {
  const others = excludingBlocks(bloc, blocks);
  const reads = useQueries({
    queries: others.map((other) => formReadQuery(other, org)),
  });
  return others
    .filter(
      (other, at) =>
        formStatus(
          other.schema as {
            properties?: Record<string, unknown>;
            required?: string[];
          },
          reads[at]?.data,
        ) === "configured",
    )
    .map((other) => other.title);
}

/**
 * A form block's state: what its route reads, what is typed, and the save. Shared by the inline form
 * (`BlocFormulaire`) and the Identity page's summary and edit drawer.
 */
export function useFormBlock(bloc: AdminForm, org: string) {
  const { t } = useMessages();
  const client = useQueryClient();
  const schema = bloc.schema as JsonSchema;
  const lu = useFormRead(bloc, org);
  const [saisie, setSaisie] = useState<Record<string, unknown> | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const values = saisie ?? { ...defaultValues(schema), ...(lu.data ?? {}) };
  const missing = missingFields(schema, values);

  /** Saves; true when the write went through. */
  async function save(): Promise<boolean> {
    setMessage(null);
    setError(null);
    try {
      // Only the schema's fields: the read may return more (a complete state), and a strict write
      // route would refuse the rest.
      const fields = new Set(Object.keys(schema.properties ?? {}));
      const body = Object.fromEntries(
        Object.entries(values).filter(([nom]) => fields.has(nom)),
      );
      await api.sectionCall(
        bloc.write_method ?? "PUT",
        fillPath(bloc.write, org),
        body,
      );
      setMessage(t("admin.sectionBlocks.saved"));
      setSaisie(null);
      await lu.refetch();
      // A preview beside the form shows what this write changed.
      await client.invalidateQueries({ queryKey: ["admin-preview", org] });
      return true;
    } catch (cause) {
      const refusal =
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused");
      setMessage(refusal);
      setError(refusal);
      return false;
    }
  }

  return {
    schema,
    read: lu,
    values,
    setSaisie,
    missing,
    dirty: saisie !== null,
    save,
    message,
    error,
    /** Drops what was typed and the messages: a cancelled edit. */
    reset: () => {
      setSaisie(null);
      setMessage(null);
      setError(null);
    },
  };
}

function BlocFormulaire({
  bloc,
  blocks,
  org,
}: {
  bloc: AdminForm;
  blocks: AdminSection["blocks"];
  org: string;
}) {
  const { t } = useMessages();
  const excludedBy = useExcludedBy(bloc, blocks, org);
  const form = useFormBlock(bloc, org);
  const { schema, read: lu, values, setSaisie, message } = form;

  return (
    <Card
      title={bloc.title}
      action={
        <Button
          size="sm"
          tone="primary"
          onClick={() => void form.save()}
          disabled={!form.dirty || form.missing.length > 0}
        >
          {t("admin.group.save")}
        </Button>
      }
    >
      {bloc.description && (
        <p className="mb-3 text-sm text-ink-muted">{bloc.description}</p>
      )}
      <FormFacts facts={bloc.facts} values={lu.data} />
      {excludedBy.length > 0 && (
        <Alert tone="warn" className="mb-3">
          {t("admin.identity.excludedBy", {
            others: excludedBy.join(", "),
            title: bloc.title,
          })}
        </Alert>
      )}
      {lu.error ? (
        <ErrorNote>{String(lu.error)}</ErrorNote>
      ) : (
        <SchemaForm
          schema={schema}
          value={values}
          onChange={setSaisie}
          disabled={lu.isLoading}
          org={org}
        />
      )}
      {message && (
        <p className="mt-2 text-sm" role="status">
          {message}
        </p>
      )}
    </Card>
  );
}

export type { SectionRow };

/** The page of a section's table block: its creation page and its rows' pages hang under it. */
export function sectionBlockHref(sectionId: string, index: number): string {
  return `/admin/x/${encodeURIComponent(sectionId)}/${index}`;
}

/** The rows of a table block: an array, or `{items: [...]}`. */
export function useSectionRows(bloc: AdminTable, org: string) {
  return useQuery({
    queryKey: ["admin-table", org, bloc.list],
    queryFn: async () => {
      const response = await api.sectionCall<unknown>(
        "GET",
        fillPath(bloc.list, org),
      );
      return (
        Array.isArray(response)
          ? response
          : ((response as { items?: unknown[] })?.items ?? [])
      ) as SectionRow[];
    },
  });
}

/** A row's key, as the block's paths take it (`row_key`, `id` by default). */
export function rowKeyOf(bloc: AdminTable, row: SectionRow): string {
  const value = row[bloc.row_key ?? "id"];
  return value === undefined || value === null ? "" : String(value);
}

/** A cell's value as words: what the search finds a row by. */
function cellText(value: unknown): string {
  if (value === undefined || value === null) return "";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

/** A cell's value as the column sorts it: numbers as numbers, the rest as text. */
function cellSortValue(value: unknown): string | number | null {
  if (value === undefined || value === null || value === "") return null;
  if (typeof value === "number") return value;
  if (typeof value === "boolean") return value ? 1 : 0;
  return cellText(value);
}

/**
 * A table block is the console's list (OR-1204A, ADR 0265): search over every column, pages, every column
 * sortable, a row opening its own page, the declared row actions in a last cell, the declared bulk actions
 * above the table once rows are ticked, and a Create button opening the creation page.
 */
export function BlocTable({
  bloc,
  org,
  href,
  toolbar,
  above,
}: {
  bloc: AdminTable;
  org: string;
  /** The block's page (`sectionBlockHref`): where its rows and its creation open. */
  href: string;
  /** Beside the table's search (the Identity page puts its token-creation button there). */
  toolbar?: ReactNode;
  /** Between the description and the table. */
  above?: ReactNode;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const rows = useSectionRows(bloc, org);
  // The parameters of a bulk action, asked once for the whole selection. A ref, read when the gesture runs:
  // the table keeps the action it is confirming as it was when its button was pressed. The state redraws.
  const bulkValues = useRef<Record<string, Record<string, unknown>>>({});
  const [, redraw] = useState(0);
  const setBulkValues = (key: string, next?: Record<string, unknown>) => {
    if (next) bulkValues.current = { ...bulkValues.current, [key]: next };
    else {
      bulkValues.current = Object.fromEntries(
        Object.entries(bulkValues.current).filter(([name]) => name !== key),
      );
    }
    redraw((n) => n + 1);
  };
  const keyOf = (row: SectionRow) => rowKeyOf(bloc, row);
  const rowActions = bloc.row_actions ?? [];

  const columns: DataColumn<SectionRow>[] = bloc.columns.map((colonne) => ({
    key: colonne.key,
    header: colonne.label,
    cell: (row) => (
      <Cellule valeur={row[colonne.key]} format={colonne.format} />
    ),
    sortValue: (row) => cellSortValue(row[colonne.key]),
  }));
  if (rowActions.length > 0)
    columns.push({
      key: "__row_actions",
      // A phone has no room for them beside the columns: the row opens its own page, which offers them.
      className: "max-sm:hidden",
      header: (
        <span className="sr-only">{t("admin.sectionBlocks.actions")}</span>
      ),
      cell: (row) => (
        // A click in an action's confirmation (its text, its form) stays there: it does not open the row.
        // The keyboard never opens a row from here (only the first cell's link does): no key handler to pair.
        // eslint-disable-next-line jsx-a11y/no-static-element-interactions, jsx-a11y/click-events-have-key-events
        <span
          className="inline-flex flex-wrap gap-2"
          onClick={(event) => event.stopPropagation()}
        >
          {actionsOf(rowActions, row).map((action) => (
            <BoutonDAction
              key={action.label}
              action={action}
              org={org}
              itemKey={keyOf(row)}
              row={row}
              onDone={() => void rows.refetch()}
            />
          ))}
        </span>
      ),
    });

  const bulkActions: BulkAction<SectionRow>[] = (bloc.bulk_actions ?? []).map(
    (action, index) => {
      const key = `bulk-${index}`;
      const params = action.params as JsonSchema | undefined;
      const values = () => bulkValues.current[key] ?? {};
      return {
        key,
        label: action.label,
        tone: action.danger ? "danger" : "default",
        confirmLabel: t("admin.sectionBlocks.confirm", { label: action.label }),
        confirm: (chosen) => (
          <div className="space-y-2">
            <p>
              {t("admin.sectionBlocks.bulkQuestion", {
                label: action.label,
                n: chosen.length,
              })}
            </p>
            {action.confirm && <p>{action.confirm}</p>}
            {params && (
              <SchemaForm
                schema={params}
                value={values()}
                onChange={(next) => setBulkValues(key, next)}
                org={org}
              />
            )}
          </div>
        ),
        run: async (chosen) => {
          const given = values();
          if (params) {
            const missing = missingFields(params, given);
            if (missing.length > 0)
              throw new Error(
                t("admin.sectionBlocks.bulkMissing", {
                  fields: missing.join(", "),
                }),
              );
          }
          // One call per row, one after the other: a refusal of one does not stop the others, and is said.
          const refused: string[] = [];
          for (const row of chosen) {
            try {
              await api.sectionCall(
                action.method ?? "POST",
                fillPath(action.path, org, keyOf(row)),
                params ? given : undefined,
              );
            } catch (cause) {
              refused.push(
                `${keyOf(row)}: ${cause instanceof Error ? cause.message : t("admin.policyCeiling.refused")}`,
              );
            }
          }
          setBulkValues(key);
          await client.invalidateQueries({ queryKey: ["admin-table", org] });
          if (refused.length > 0)
            throw new Error(
              t("admin.sectionBlocks.bulkRefused", {
                n: refused.length,
                total: chosen.length,
                detail: refused.join("; "),
              }),
            );
        },
      };
    },
  );

  return (
    <Card title={bloc.title}>
      {bloc.description && (
        <p className="mb-3 text-sm text-ink-muted">{bloc.description}</p>
      )}
      {above}
      {rows.error && <ErrorNote>{String(rows.error)}</ErrorNote>}
      {rows.data && (
        <DataTable
          toolbar={toolbar}
          rows={rows.data}
          columns={columns}
          rowKey={(row) => keyOf(row) || JSON.stringify(row)}
          searchText={(row) =>
            bloc.columns.map((colonne) => cellText(row[colonne.key])).join(" ")
          }
          searchPlaceholder={t("admin.sectionBlocks.search", {
            title: bloc.title,
          })}
          rowHref={(row) => `${href}/rows/${encodeURIComponent(keyOf(row))}`}
          bulkActions={bulkActions.length > 0 ? bulkActions : undefined}
          createHref={bloc.create ? `${href}/new` : undefined}
          createLabel={bloc.create?.label}
          empty={t("admin.sectionBlocks.nothingYet")}
          caption={bloc.title}
        />
      )}
    </Card>
  );
}

export function Cellule({
  valeur,
  format,
}: {
  valeur: unknown;
  format?: string;
}) {
  if (valeur === undefined || valeur === null || valeur === "")
    return <span className="text-ink-muted">—</span>;
  if (format === "date") return <>{shortDate(String(valeur))}</>;
  if (format === "badge") return <Badge tone="neutral">{String(valeur)}</Badge>;
  if (format === "code")
    return <code className="text-xs">{String(valeur)}</code>;
  // Capped: a long address is cut (whole in its tooltip) rather than pushing the other columns out.
  if (format === "link")
    return (
      <span className="inline-flex max-w-72">
        <AddressLink value={String(valeur)} />
      </span>
    );
  return <>{cellWords(valeur)}</>;
}

/** An object cell as words: a list joined, a flat map as `a → b; c → d`; anything deeper stays JSON. */
export function cellWords(value: unknown): string {
  if (typeof value !== "object" || value === null) return String(value);
  const simple = (v: unknown) =>
    typeof v === "string" || typeof v === "number" || typeof v === "boolean";
  if (Array.isArray(value))
    return value.every(simple) ? value.join(", ") : JSON.stringify(value);
  const entries = Object.entries(value);
  if (entries.every(([, v]) => simple(v)))
    return entries.map(([k, v]) => `${k} → ${String(v)}`).join("; ");
  return JSON.stringify(value);
}

/**
 * Where a `reauth` action waits while the browser goes through the IdP: the step-up is a full
 * navigation, so the React state — what the administrator typed — is gone when the page comes back.
 * The tab's storage only, and only for a while: an old intent is not replayed.
 */
export const PENDING_ACTION_KEY = storedName("admin.pending-action");
const PENDING_ACTION_TTL_MS = 15 * 60 * 1000;

type PendingAction = {
  method: string;
  path: string;
  values: Record<string, unknown>;
  at: number;
};

function keepPendingAction(
  method: string,
  path: string,
  values: Record<string, unknown>,
): void {
  try {
    const pending: PendingAction = { method, path, values, at: Date.now() };
    window.sessionStorage.setItem(PENDING_ACTION_KEY, JSON.stringify(pending));
  } catch {
    // No storage (private window, blocked site data): the action is simply typed again.
  }
}

function dropPendingAction(): void {
  try {
    window.sessionStorage.removeItem(PENDING_ACTION_KEY);
  } catch {
    // Nothing kept, nothing to drop.
  }
}

/** The values of the action interrupted by a step-up, if it is THIS one (same method, same filled path). */
function pendingActionValues(
  method: string,
  path: string,
): Record<string, unknown> | null {
  try {
    const raw = window.sessionStorage.getItem(PENDING_ACTION_KEY);
    if (!raw) return null;
    const pending = JSON.parse(raw) as PendingAction;
    if (pending.method !== method || pending.path !== path) return null;
    if (!(Date.now() - pending.at < PENDING_ACTION_TTL_MS)) return null;
    return pending.values ?? {};
  } catch {
    return null;
  }
}

/**
 * An action: confirmed when the manifest asks for it, its parameters asked for first. A `reauth`
 * action needs a fresh sign-in: `lib/api.ts` follows `step_up_required` through the IdP. Back
 * from it, the interrupted action opens again, filled in, and waits for a NEW confirmation: it is
 * never sent on its own (S42-04b).
 */
export function BoutonDAction({
  action,
  org,
  itemKey,
  row,
  onDone,
  onCancel,
  openAtFirst = false,
}: {
  action: AdminAction;
  org: string;
  itemKey?: string;
  /** The row a row action acts on: what its `prefill` reads. */
  row?: SectionRow;
  onDone?: () => void;
  /** Cancel leaves (a creation page goes back to its list) instead of closing the form. */
  onCancel?: () => void;
  /** The form is shown at once: a creation page is nothing else. */
  openAtFirst?: boolean;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const params = action.params as JsonSchema | undefined;
  const method = action.method ?? "POST";
  const path = fillPath(action.path, org, itemKey);
  const [resumed] = useState(() =>
    action.reauth ? pendingActionValues(method, path) : null,
  );
  const [ouvert, setOuvert] = useState(openAtFirst || resumed !== null);
  const prefill = prefillOf(action, row);
  const [valeurs, setValeurs] = useState<Record<string, unknown>>(
    resumed ?? prefill.values,
  );
  const form =
    params &&
    formOf(params, prefill.kept, t("admin.sectionBlocks.secretKept"));
  const [message, setMessage] = useState<string | null>(
    resumed !== null ? t("admin.sectionBlocks.refreshed") : null,
  );
  const aConfirmer = Boolean(action.confirm || params || action.danger);
  // While the call runs, its button says so and cannot be pressed again (OR-1204-18): creating an
  // organisation held the page for minutes with nothing on screen, and a second press raced the first.
  const [enCours, setEnCours] = useState(false);
  // A refusal is drawn as one, apart from the "done" status: a grey line under the form read as nothing.
  const [refus, setRefus] = useState<string | null>(null);

  useEffect(() => {
    if (resumed !== null) dropPendingAction();
  }, [resumed]);

  async function agir() {
    if (enCours) return;
    setMessage(null);
    setRefus(null);
    setEnCours(true);
    const body = params ? sentBy(valeurs, prefill) : undefined;
    if (action.reauth) keepPendingAction(method, path, body ?? {});
    try {
      await api.sectionCall(method, path, body);
      if (action.reauth) dropPendingAction();
      setOuvert(false);
      setValeurs({});
      setMessage(t("admin.sectionBlocks.done", { label: action.label }));
      onDone?.();
      await client.invalidateQueries({ queryKey: ["admin-table", org] });
    } catch (cause) {
      // A 401 sends the browser to the IdP and back: the action waits for it. Any other refusal
      // is final, and said here.
      if (action.reauth && !(cause instanceof ApiError && cause.status === 401))
        dropPendingAction();
      setRefus(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    } finally {
      setEnCours(false);
    }
  }

  if (!ouvert) {
    return (
      <span className="inline-flex items-center gap-2">
        <Button
          size="sm"
          tone={action.danger ? "danger" : "default"}
          onClick={() => {
            if (!aConfirmer) return void agir();
            // The row as it is now, not as it was when the button was drawn.
            if (action.prefill) setValeurs(prefill.values);
            setOuvert(true);
          }}
          disabled={enCours}
          aria-busy={enCours || undefined}
        >
          {enCours
            ? t("admin.sectionBlocks.working", { label: action.label })
            : action.label}
        </Button>
        {message && (
          <span className="text-xs" role="status">
            {message}
          </span>
        )}
        {refus && (
          <span className="text-xs text-danger-text" role="alert">
            {refus}
          </span>
        )}
      </span>
    );
  }
  return (
    <div
      className="space-y-2 rounded border border-line p-2"
      role="group"
      aria-label={t("admin.sectionBlocks.confirm", { label: action.label })}
    >
      {action.confirm && <p className="text-sm">{action.confirm}</p>}
      {action.reauth && (
        <p className="text-xs text-ink-muted">
          {t("admin.sectionBlocks.reauth")}
        </p>
      )}
      {form && (
        <SchemaForm
          schema={form}
          value={valeurs}
          onChange={setValeurs}
          org={org}
        />
      )}
      <span className="inline-flex gap-2">
        <Button
          size="sm"
          tone={action.danger ? "danger" : "primary"}
          onClick={() => void agir()}
          disabled={
            enCours ||
            (form ? missingFields(form, valeurs).length > 0 : false)
          }
          aria-busy={enCours || undefined}
        >
          {enCours
            ? t("admin.sectionBlocks.working", { label: action.label })
            : t("admin.sectionBlocks.confirm", { label: action.label })}
        </Button>
        <Button
          size="sm"
          disabled={enCours}
          onClick={() => {
            if (onCancel) return onCancel();
            setOuvert(false);
            setMessage(null);
            setRefus(null);
          }}
        >
          {t("admin.openTokens.cancel")}
        </Button>
      </span>
      {message && (
        <p className="text-xs" role="status">
          {message}
        </p>
      )}
      {refus && <ErrorNote>{refus}</ErrorNote>}
    </div>
  );
}

/** A secret shown once: displayed here, never kept, neither in request memory nor elsewhere. */
export function SecretOnceBody({
  bloc,
  org,
}: {
  bloc: AdminSecretOnce;
  org: string;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const params = bloc.params as JsonSchema | undefined;
  const [valeurs, setValeurs] = useState<Record<string, unknown>>({});
  const [secret, setSecret] = useState<string | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  async function obtenir() {
    setErreur(null);
    try {
      const secretResponse = await api.sectionCall<Record<string, unknown>>(
        bloc.method ?? "POST",
        fillPath(bloc.path, org),
        params ? valeurs : undefined,
      );
      setSecret(String(secretResponse?.[bloc.secret_field] ?? ""));
      setValeurs({});
      await client.invalidateQueries({ queryKey: ["admin-table", org] });
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    }
  }

  return (
    <>
      {secret ? (
        <div className="space-y-2" data-testid="secret-once">
          <p className="text-sm text-warn">
            {t("admin.sectionBlocks.copyNow")}
          </p>
          <Input
            readOnly
            aria-label={t("admin.sectionBlocks.theSecret", {
              label: bloc.label,
            })}
            value={secret}
            className="w-full font-mono"
          />
          <Button size="sm" onClick={() => setSecret(null)}>
            {t("admin.sectionBlocks.copied")}
          </Button>
        </div>
      ) : (
        <div className="space-y-3">
          {params && (
            <SchemaForm
              schema={params}
              value={valeurs}
              onChange={setValeurs}
              org={org}
            />
          )}
          {bloc.confirm && (
            <p className="text-sm text-ink-muted">{bloc.confirm}</p>
          )}
          <Button
            tone="accent"
            onClick={() => void obtenir()}
            disabled={
              params ? missingFields(params, valeurs).length > 0 : false
            }
          >
            {bloc.label}
          </Button>
          {erreur && <ErrorNote>{erreur}</ErrorNote>}
        </div>
      )}
    </>
  );
}

/** A secret shown once, as a card of its own. */
export function BlocSecret({
  bloc,
  org,
}: {
  bloc: AdminSecretOnce;
  org: string;
}) {
  return (
    <Card title={bloc.label}>
      {bloc.description && (
        <p className="mb-3 text-sm text-ink-muted">{bloc.description}</p>
      )}
      <SecretOnceBody bloc={bloc} org={org} />
    </Card>
  );
}

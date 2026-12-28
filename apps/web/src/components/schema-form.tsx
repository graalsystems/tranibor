// SPDX-License-Identifier: Apache-2.0
"use client";

import { Download, FileCheck2 } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { DataHandlingField } from "@/components/data-handling-field";
import { GitHubRepoField } from "@/components/github-repo-field";
import { FieldHelp, whereToFind } from "@/components/info-tip";
import { Button, Input, Select, Textarea, buttonClasses } from "@/components/ui";
import { api, type SectionAssetDetails } from "@/lib/api";
import { cn } from "@/lib/cn";
import { intlLocale } from "@/lib/format";
import { translate, useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { safeAsset } from "@/lib/served-theme";

/**
 * A form drawn from a JSON Schema: that of an administration section declared by an
 * extension (ADR 0032), tomorrow that of a connector (ADR 0034). Built here rather than with `@rjsf`:
 * the bundle budget, and only the cases that are used: an object of scalars, of choices, of lists,
 * of fixed objects (nested fields), of closed lists (`items.enum`: checkboxes), of typed lists (integers,
 * URIs), of multi-line texts (`format: "multiline"`: a PEM certificate) and of mappings
 * (`type: "object"` of strings: an IdP group -> a role group), one per line.
 *
 * The API remains the judge: this form refuses only what is missing, it does not revalidate the schema.
 */
export type JsonSchema = {
  type?: string;
  title?: string;
  description?: string;
  format?: string;
  enum?: unknown[];
  items?: JsonSchema;
  additionalProperties?: JsonSchema | boolean;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  default?: unknown;
  /** `format: "asset"` (S42-13): where the chosen file is POSTed, what it may be, and how large. */
  "x-upload"?: string;
  "x-accept"?: string[];
  "x-max-bytes"?: number;
  /** `format: "asset"` (S95-21): where the current file is described (JSON) and downloaded, `{org}` and `{ref}` filled in. */
  "x-details"?: string;
  "x-download"?: string;
  /** Where the project's configuration declares this repository, and the others it also covers (ADR 0298). */
  "x-from-project"?: string;
  "x-covers"?: string;
  /** One line under the field (S86-05): what to put there, in a word the person who fills it knows. */
  "x-help"?: string;
  /** Shown in an empty text field. */
  "x-placeholder"?: string;
  /** A documentation link under the field: an `https:` URL, or `{ href, label }`; any other scheme is not drawn. */
  "x-link"?: string | { href: string; label?: string };
  /** A local reference (`#/$defs/name`, `#/definitions/name`): resolved against the form's root schema. */
  $ref?: string;
  $defs?: Record<string, JsonSchema>;
  definitions?: Record<string, JsonSchema>;
  /** `oneOf`/`anyOf` of constants (a labelled choice) or of simple types (a nullable or mixed scalar). */
  oneOf?: JsonSchema[];
  anyOf?: JsonSchema[];
  const?: unknown;
};

/** The documentation link a field's `x-link` names, only when it is a plain `https:` URL (a schema is a plugin's). */
export function docLink(
  raw: JsonSchema["x-link"],
): { href: string; label: string } | undefined {
  const href = typeof raw === "string" ? raw : raw?.href;
  if (typeof href !== "string" || !/^https:\/\/[^\s"'<>]+$/.test(href))
    return undefined;
  const label =
    typeof raw === "object" &&
    typeof raw.label === "string" &&
    raw.label.trim() !== ""
      ? raw.label
      : "Documentation";
  return { href, label };
}

/** A schema as the form draws it: references resolved, `oneOf`/`anyOf` of simple things collapsed. */
type Drawn = JsonSchema & {
  /** Labelled constants (`oneOf: [{const, title}]`), drawn as a choice. */
  choices?: { value: unknown; label: string }[];
  /** Several simple types (`anyOf: [{type: string}, {type: integer}]`): one text field, typed on the way out. */
  mixed?: string[];
};

const MAX_DEPTH = 8;

const english: Translate = (key, values) => translate("en", key, values);

function lookup(ref: string, root: JsonSchema): JsonSchema | undefined {
  const match = /^#\/(\$defs|definitions)\/([^/]+)$/.exec(ref);
  if (!match) return undefined;
  const table = match[1] === "$defs" ? root.$defs : root.definitions;
  return table?.[decodeURIComponent(match[2] ?? "")];
}

/** Follows local references (a loop stops after a few hops); the node's own keywords win over the target's. */
export function resolveRef(node: JsonSchema, root: JsonSchema): JsonSchema {
  let current = node;
  for (let hop = 0; hop < MAX_DEPTH && current.$ref; hop += 1) {
    const { $ref, ...own } = current;
    const target = lookup($ref, root);
    if (!target) return own;
    current = { ...target, ...own };
  }
  return current;
}

const SIMPLE = new Set(["string", "integer", "number"]);

/** What the form draws for a node: `$ref` followed, a constants `oneOf`/`anyOf` as choices, simple types merged. */
export function drawn(node: JsonSchema, root: JsonSchema): Drawn {
  const resolved = resolveRef(node, root);
  const branches = (resolved.oneOf ?? resolved.anyOf ?? []).map((b) =>
    resolveRef(b, root),
  );
  if (branches.length === 0) return resolved;
  const rest: JsonSchema = { ...resolved };
  delete rest.oneOf;
  delete rest.anyOf;
  const live = branches.filter((b) => b.type !== "null");
  const constant = (b: JsonSchema) =>
    b.const !== undefined || (b.enum?.length === 1 && !b.type);
  if (live.length > 0 && live.every(constant)) {
    const choices = live.map((b) => {
      const value = b.const !== undefined ? b.const : b.enum?.[0];
      return { value, label: b.title ?? String(value) };
    });
    return { ...rest, choices };
  }
  const types = live.map((b) => b.type ?? "");
  if (live.length > 0 && types.every((t) => SIMPLE.has(t))) {
    const distinct = [...new Set(types)];
    const first = live[0] ?? {};
    return distinct.length === 1
      ? { ...first, ...rest, type: distinct[0] }
      : { ...rest, type: "string", format: first.format, mixed: distinct };
  }
  if (live.length === 1) return { ...live[0], ...rest };
  return resolved; // a union of objects: left to the API (and drawn as a mapping, as before)
}

/** The value a typed text stands for in a field that takes several simple types. */
export function mixedValue(raw: string, types: string[]): unknown {
  const numeric = types.includes("integer") || types.includes("number");
  if (
    numeric &&
    raw.trim() !== "" &&
    Number.isFinite(Number(raw)) &&
    String(Number(raw)) === raw.trim()
  ) {
    return Number(raw);
  }
  return raw;
}

type Values = Record<string, unknown>;

/**
 * The schema without some fields (properties and `required` entries). A plugin server's descriptor lists
 * its secret fields among its properties, for their `x-env` and `x-help`; a secret is never a setting, so
 * the settings form and its "save" rule are drawn from the schema without them.
 */
export function withoutFields(
  schema: JsonSchema,
  names: readonly string[],
): JsonSchema {
  if (names.length === 0) return schema;
  const properties = Object.fromEntries(
    Object.entries(schema.properties ?? {}).filter(
      ([name]) => !names.includes(name),
    ),
  );
  const next: JsonSchema = { ...schema, properties };
  if (schema.required)
    next.required = schema.required.filter((name) => !names.includes(name));
  return next;
}

/**
 * The required fields left empty: enough to disable "save" before the API. With `nested`, a required field of a
 * required object counts too (`user_consent.client_id`): a form that draws it must not save without it.
 */
export function missingFields(
  schema: JsonSchema,
  values: Values,
  nested = false,
): string[] {
  return (schema.required ?? []).flatMap((name) => {
    const inner = nested ? schema.properties?.[name] : undefined;
    if (inner?.type === "object" && inner.properties)
      return missingFields(inner, objectOf(values[name]), true).map(
        (field) => `${name}.${field}`,
      );
    return empty(values[name]) ? [name] : [];
  });

  function empty(value: unknown): boolean {
    if (value === undefined || value === null || value === "") return true;
    if (Array.isArray(value)) return value.length === 0;
    return typeof value === "object" && Object.keys(value).length === 0;
  }
}

function objectOf(value: unknown): Values {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Values)
    : {};
}

/**
 * The values a form starts from: those already saved, and for each REQUIRED field what the schema leaves no choice
 * about (`const`) or proposes (`default`), in the required objects too. An optional field is left out, as it is.
 */
export function startingValues(
  schema: JsonSchema,
  values: Values,
  root: JsonSchema = schema,
  depth = 0,
): Values {
  const next: Values = { ...values };
  if (depth > MAX_DEPTH) return next;
  for (const name of schema.required ?? []) {
    const raw = schema.properties?.[name];
    if (!raw) continue;
    const field = resolveRef(raw, root);
    if (field.const !== undefined) next[name] = field.const;
    else if (field.type === "object" && field.properties) {
      const inner = startingValues(field, objectOf(next[name]), root, depth + 1);
      if (Object.keys(inner).length > 0) next[name] = inner;
    } else if (next[name] === undefined && field.default !== undefined)
      next[name] = field.default;
  }
  return next;
}

/** The schema's default values, to seed an empty form. */
export function defaultValues(schema: JsonSchema): Values {
  const values: Values = {};
  for (const [name, propriete] of Object.entries(schema.properties ?? {})) {
    if (propriete.default !== undefined) values[name] = propriete.default;
  }
  return values;
}

export function SchemaForm({
  schema,
  value,
  onChange,
  disabled,
  org,
  connectorType,
  nestedObjects,
  root,
  depth = 0,
}: {
  schema: JsonSchema;
  value: Values;
  /** The schema `$ref`s are resolved against (the whole form's); the schema itself by default. */
  root?: JsonSchema;
  depth?: number;
  onChange: (value: Values) => void;
  disabled?: boolean;
  /** An object with named properties is drawn as its own fields (an assistant's `config_schema`), not as a `key = value` mapping. */
  nestedObjects?: boolean;
  /** Fills `{org}` in an asset field's `x-upload`; without it such a field cannot upload. */
  org?: string;
  /** The `web_search` backend type being configured: gives `data_handling` its structured editor (S40-01j). */
  connectorType?: string;
}) {
  const base = useId();
  const top = root ?? schema;
  const here = resolveRef(schema, top);
  const requis = new Set(here.required ?? []);
  const proprietes = Object.entries(here.properties ?? {});
  if (proprietes.length === 0 || depth > MAX_DEPTH) return null;
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {proprietes.map(([name, propriete]) => (
        <Field
          key={name}
          id={`${base}-${name}`}
          name={name}
          propriete={propriete}
          requis={requis.has(name)}
          value={value[name]}
          disabled={disabled}
          org={org}
          connectorType={connectorType}
          nestedObjects={nestedObjects}
          root={top}
          depth={depth}
          onChange={(next) => {
            const suivantes = { ...value };
            if (next === undefined) delete suivantes[name];
            else suivantes[name] = next;
            onChange(suivantes);
          }}
        />
      ))}
    </div>
  );
}

function Field({
  id,
  name,
  propriete: raw,
  requis,
  value,
  disabled,
  org,
  connectorType,
  nestedObjects,
  root,
  depth,
  onChange,
}: {
  id: string;
  name: string;
  propriete: JsonSchema;
  root: JsonSchema;
  depth: number;
  requis: boolean;
  value: unknown;
  disabled?: boolean;
  org?: string;
  connectorType?: string;
  nestedObjects?: boolean;
  onChange: (value: unknown) => void;
}) {
  const { t } = useMessages();
  const propriete = drawn(raw, root);
  const libelle = propriete.title ?? name.replaceAll("_", " ");
  const help =
    typeof propriete["x-help"] === "string" && propriete["x-help"].trim() !== ""
      ? propriete["x-help"]
      : undefined;
  const link = docLink(propriete["x-link"]);
  const where = (propriete.description ? whereToFind(propriete.description) : undefined) ?? link;
  const aide =
    [
      propriete.description ? `${id}-aide` : "",
      help ? `${id}-help` : "",
      where ? `${id}-link` : "",
    ]
      .filter(Boolean)
      .join(" ") || undefined;
  // The label, then the plugin's description behind an (i) and the page where the value is found (S91-34).
  const label = (
    <span className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
      <label htmlFor={id} className="text-xs text-ink-muted">
        {libelle}
        {requis && <span aria-hidden> *</span>}
        {requis && (
          <span className="sr-only"> {t("partsB.schemaForm.required")}</span>
        )}
      </label>
      <FieldHelp
        label={libelle}
        description={propriete.description}
        link={link}
        id={`${id}-aide`}
        linkId={`${id}-link`}
      />
    </span>
  );
  const indication = (
    <>
      {help && (
        <p
          id={`${id}-help`}
          className="text-xs text-ink-muted"
          data-testid={`${id}-help`}
        >
          {help}
        </p>
      )}
    </>
  );

  // What an untouched choice means: the schema's default, named, else nothing.
  const fallback =
    propriete.default === undefined || propriete.default === null
      ? undefined
      : (propriete.choices?.find((c) => Object.is(c.value, propriete.default))
          ?.label ?? String(propriete.default));
  const unset =
    fallback === undefined
      ? "—"
      : t("partsB.schemaForm.byDefault", { value: fallback });

  if (propriete.const !== undefined) {
    // One value and no other: shown, so that the person knows it, and not typed.
    return (
      <div className="space-y-1">
        {label}
        <Input
          id={id}
          readOnly
          value={String(propriete.const)}
          aria-describedby={aide}
        />
        {indication}
      </div>
    );
  }
  if (propriete.type === "boolean") {
    return (
      <div className="flex items-center gap-2">
        <input
          id={id}
          type="checkbox"
          // Left untouched, the default applies: the box shows what the system will do.
          checked={Boolean(value ?? propriete.default)}
          disabled={disabled}
          aria-describedby={aide}
          onChange={(event) => onChange(event.target.checked)}
        />
        {label}
        {indication}
      </div>
    );
  }
  let control;
  if (propriete.choices) {
    const choices = propriete.choices;
    const at = choices.findIndex((c) => Object.is(c.value, value));
    control = (
      <Select
        id={id}
        value={at < 0 ? "" : String(at)}
        disabled={disabled}
        aria-describedby={aide}
        onChange={(event) =>
          onChange(
            event.target.value === ""
              ? undefined
              : choices[Number(event.target.value)]?.value,
          )
        }
      >
        {!(requis && at >= 0) && <option value="">{unset}</option>}
        {choices.map((choice, index) => (
          <option key={index} value={String(index)}>
            {choice.label}
          </option>
        ))}
      </Select>
    );
  } else if (propriete.enum) {
    control = (
      <Select
        id={id}
        value={value === undefined ? "" : String(value)}
        disabled={disabled}
        aria-describedby={aide}
        onChange={(event) =>
          onChange(event.target.value === "" ? undefined : event.target.value)
        }
      >
        {!(requis && propriete.enum.includes(value)) && (
          <option value="">{unset}</option>
        )}
        {propriete.enum.map((choice) => (
          <option key={String(choice)} value={String(choice)}>
            {String(choice)}
          </option>
        ))}
      </Select>
    );
  } else if (propriete.format === "github-repo") {
    // A repository picked from what the Tranibor GitHub App sees, never an installation id (ADR 0073).
    control = (
      <GitHubRepoField
        id={id}
        value={typeof value === "string" ? value : ""}
        disabled={disabled}
        describedBy={aide}
        onChange={onChange}
      />
    );
  } else if (propriete.format === "asset") {
    control = (
      <AssetField
        id={id}
        propriete={propriete}
        value={value}
        disabled={disabled}
        describedBy={aide}
        org={org}
        name={name}
        onChange={onChange}
      />
    );
  } else if (
    name === "data_handling" &&
    connectorType &&
    propriete.properties?.terms_ref
  ) {
    control = (
      <DataHandlingField
        id={id}
        type={connectorType}
        value={value}
        disabled={disabled}
        onChange={onChange}
      />
    );
  } else if (
    nestedObjects &&
    propriete.type === "object" &&
    propriete.properties
  ) {
    // A fixed object (named properties): its own fields, not a `key = value` mapping.
    control = (
      <fieldset
        className="space-y-2 rounded-control border border-line p-2"
        aria-describedby={aide}
      >
        <SchemaForm
          schema={propriete}
          value={
            value && typeof value === "object" && !Array.isArray(value)
              ? (value as Values)
              : {}
          }
          disabled={disabled}
          org={org}
          nestedObjects
          root={root}
          depth={depth + 1}
          onChange={(next) =>
            onChange(Object.keys(next).length > 0 ? next : undefined)
          }
        />
      </fieldset>
    );
  } else if (propriete.type === "object") {
    control = (
      <Correspondance
        id={id}
        value={value}
        disabled={disabled}
        aide={aide}
        onChange={onChange}
      />
    );
  } else if (propriete.format === "multiline") {
    control = (
      <Textarea
        id={id}
        className="w-auto font-mono text-xs"
        rows={6}
        value={typeof value === "string" ? value : ""}
        required={requis}
        disabled={disabled}
        aria-describedby={aide}
        onChange={(event) =>
          onChange(event.target.value === "" ? undefined : event.target.value)
        }
      />
    );
  } else if (
    propriete.type === "array" &&
    propriete.items &&
    itemsOf(propriete.items, root).enum
  ) {
    control = (
      <ChoiceList
        id={id}
        choices={itemsOf(propriete.items, root).enum ?? []}
        value={value}
        disabled={disabled}
        onChange={onChange}
      />
    );
  } else if (
    nestedObjects &&
    propriete.type === "array" &&
    propriete.items &&
    itemsOf(propriete.items, root).properties
  ) {
    // A list of fixed objects: one fieldset per item, with its own fields.
    control = (
      <ObjectList
        id={id}
        items={itemsOf(propriete.items, root)}
        value={value}
        disabled={disabled}
        org={org}
        root={root}
        depth={depth + 1}
        onChange={onChange}
      />
    );
  } else if (propriete.type === "array") {
    control = (
      <ListField
        id={id}
        items={propriete.items && itemsOf(propriete.items, root)}
        value={value}
        disabled={disabled}
        aide={aide}
        onChange={onChange}
      />
    );
  } else {
    const isNumber =
      propriete.type === "integer" || propriete.type === "number";
    control = (
      <Input
        id={id}
        type={inputType(propriete, isNumber)}
        placeholder={propriete["x-placeholder"]}
        value={value === undefined || value === null ? "" : String(value)}
        required={requis}
        disabled={disabled}
        aria-describedby={aide}
        onChange={(event) => {
          const raw = event.target.value;
          if (raw === "") return onChange(undefined);
          if (propriete.type === "integer")
            return onChange(Number.parseInt(raw, 10));
          if (propriete.type === "number") return onChange(Number(raw));
          if (propriete.mixed)
            return onChange(mixedValue(raw, propriete.mixed));
          return onChange(raw);
        }}
      />
    );
  }
  return (
    <div
      className={
        name === "data_handling" && connectorType
          ? "space-y-1 md:col-span-2"
          : "space-y-1"
      }
    >
      {label}
      {control}
      {indication}
    </div>
  );
}

/** An array's item schema, resolved (`items: {$ref}`; a choice of constants as an `enum`). */
function itemsOf(items: JsonSchema, root: JsonSchema): JsonSchema {
  const item = drawn(items, root);
  const choices = item.choices?.map((c) => c.value);
  return choices ? { ...item, enum: choices } : item;
}

/** A list of fixed objects (`items` with named properties): add, edit and remove whole items. */
function ObjectList({
  id,
  items,
  value,
  disabled,
  org,
  root,
  depth,
  onChange,
}: {
  id: string;
  items: JsonSchema;
  value: unknown;
  disabled?: boolean;
  org?: string;
  root: JsonSchema;
  depth: number;
  onChange: (value: unknown) => void;
}) {
  const { t } = useMessages();
  const list = Array.isArray(value) ? (value as Values[]) : [];
  const commit = (next: Values[]) =>
    onChange(next.length > 0 ? next : undefined);
  return (
    <div id={id} role="group" className="space-y-2">
      {list.map((entry, index) => (
        <fieldset
          key={index}
          className="space-y-2 rounded-control border border-line p-2"
        >
          <SchemaForm
            schema={items}
            value={entry && typeof entry === "object" ? entry : {}}
            disabled={disabled}
            org={org}
            nestedObjects
            root={root}
            depth={depth}
            onChange={(next) =>
              commit(list.map((e, i) => (i === index ? next : e)))
            }
          />
          <Button
            size="sm"
            tone="default"
            type="button"
            disabled={disabled}
            onClick={() => commit(list.filter((_, i) => i !== index))}
          >
            {t("partsB.schemaForm.removeItem", { n: index + 1 })}
          </Button>
        </fieldset>
      ))}
      <Button
        size="sm"
        tone="default"
        type="button"
        disabled={disabled}
        onClick={() => commit([...list, {}])}
      >
        {t("partsB.schemaForm.addItem")}
      </Button>
    </div>
  );
}

function inputType(propriete: JsonSchema, isNumber: boolean): string {
  if (isNumber) return "number";
  const byFormat: Record<string, string> = {
    date: "date",
    password: "password",
    uri: "url",
    email: "email",
  };
  return byFormat[propriete.format ?? ""] ?? "text";
}

/** One item of a list as the schema types it (`integer` and `number` lists hold numbers, not strings). */
export function listItem(raw: string, items: JsonSchema | undefined): unknown {
  if (items?.type === "integer") return Number.parseInt(raw, 10);
  if (items?.type === "number") return Number(raw);
  return raw;
}

/**
 * A list, comma separated. The typed text stays as typed (a trailing comma is kept: the next item comes
 * after it), and it follows the value when that changes from elsewhere.
 */
function ListField({
  id,
  items,
  value,
  disabled,
  aide,
  onChange,
}: {
  id: string;
  items?: JsonSchema;
  value: unknown;
  disabled?: boolean;
  aide?: string;
  onChange: (value: unknown) => void;
}) {
  const { t } = useMessages();
  const written = Array.isArray(value) ? value.join(", ") : "";
  const [text, setText] = useState(written);
  const [seen, setSeen] = useState(written);
  if (written !== seen) {
    setSeen(written);
    const typed = text
      .split(",")
      .map((part) => part.trim())
      .filter(Boolean)
      .join(", ");
    if (typed !== written) setText(written);
  }
  return (
    <Input
      id={id}
      type={items?.format === "uri" ? "url" : "text"}
      value={text}
      placeholder={t("partsB.schemaForm.commaSeparated")}
      disabled={disabled}
      aria-describedby={aide}
      onChange={(event) => {
        setText(event.target.value);
        const list = event.target.value
          .split(",")
          .map((part) => part.trim())
          .filter(Boolean)
          .map((part) => listItem(part, items))
          .filter((item) => typeof item !== "number" || !Number.isNaN(item));
        onChange(list.length > 0 ? list : undefined);
      }}
    />
  );
}

/** A list whose items are a closed set (`items.enum`): one checkbox per choice. */
function ChoiceList({
  id,
  choices,
  value,
  disabled,
  onChange,
}: {
  id: string;
  choices: unknown[];
  value: unknown;
  disabled?: boolean;
  onChange: (value: unknown) => void;
}) {
  const chosen = Array.isArray(value) ? value : [];
  return (
    <div id={id} role="group" className="flex flex-wrap gap-3">
      {choices.map((choice) => (
        <label key={String(choice)} className="flex items-center gap-1 text-sm">
          <input
            type="checkbox"
            checked={chosen.includes(choice)}
            disabled={disabled}
            onChange={(event) => {
              const next = event.target.checked
                ? choices.filter((c) => c === choice || chosen.includes(c))
                : chosen.filter((c) => c !== choice);
              onChange(next.length > 0 ? next : undefined);
            }}
          />
          {String(choice)}
        </label>
      ))}
    </div>
  );
}

/** `key = value`, one per line: what is read, and what is typed. */
export function parseMapping(text: string): {
  values: Record<string, string>;
  unreadable: number[];
} {
  const parsed: Record<string, string> = {};
  const unreadable: number[] = [];
  text.split("\n").forEach((line, index) => {
    if (!line.trim()) return;
    const egal = line.indexOf("=");
    const key = egal < 0 ? "" : line.slice(0, egal).trim();
    if (!key) {
      unreadable.push(index + 1);
      return;
    }
    parsed[key] = line.slice(egal + 1).trim();
  });
  return { values: parsed, unreadable };
}

function writeMapping(value: unknown): string {
  if (!value || typeof value !== "object" || Array.isArray(value)) return "";
  return Object.entries(value as Record<string, unknown>)
    .map(([cle, contenu]) => `${cle} = ${String(contenu)}`)
    .join("\n");
}

/**
 * A mapping, one line per pair. The typed text stays as it is while typing; an
 * unreadable line is reported, never erased; and it follows the value when it changes from elsewhere (the
 * form's read arrives after its first render).
 */
function Correspondance({
  id,
  value,
  disabled,
  aide,
  onChange,
}: {
  id: string;
  value: unknown;
  disabled?: boolean;
  aide?: string;
  onChange: (value: unknown) => void;
}) {
  const { t } = useMessages();
  const [text, setTexte] = useState(() => writeMapping(value));
  const [recue, setRecue] = useState(value);
  if (value !== recue) {
    // A value that came from elsewhere (the read) replaces the text; one that was just typed does not.
    setRecue(value);
    const tapee = parseMapping(text).values;
    if (JSON.stringify(tapee) !== JSON.stringify(value ?? {}))
      setTexte(writeMapping(value));
  }
  const { unreadable } = parseMapping(text);
  return (
    <>
      <Textarea
        id={id}
        className="w-full font-mono"
        rows={4}
        value={text}
        placeholder={t("partsB.schemaForm.keyValue")}
        disabled={disabled}
        aria-describedby={aide}
        onChange={(event) => {
          setTexte(event.target.value);
          const { values } = parseMapping(event.target.value);
          onChange(Object.keys(values).length > 0 ? values : undefined);
        }}
      />
      {unreadable.length > 0 && (
        <p className="text-xs text-danger-text" role="alert">
          {t(
            unreadable.length > 1
              ? "partsB.schemaForm.unreadableMany"
              : "partsB.schemaForm.unreadableOne",
            {
              lines: unreadable.join(", "),
            },
          )}
        </p>
      )}
    </>
  );
}

/** The path an asset field uploads to, `{org}` filled in; null when it cannot be (no org, or another placeholder). */
export function uploadPath(
  template: string | undefined,
  org: string | undefined,
): string | null {
  if (!template) return null;
  if (template.includes("{org}")) {
    if (!org) return null;
    template = template.replaceAll("{org}", encodeURIComponent(org));
  }
  return /[{}]/.test(template) ? null : template;
}

/**
 * The path that describes or serves an asset field's current file (`x-details`, `x-download`, S95-21): `{org}`
 * and `{ref}` filled in, each encoded; null when it cannot be (no org, no file, or another placeholder).
 */
export function assetPath(
  template: string | undefined,
  org: string | undefined,
  ref: string | null,
): string | null {
  if (!template || !ref) return null;
  return uploadPath(
    template.replaceAll("{ref}", encodeURIComponent(ref)),
    org,
  );
}

/** A file's size in the reader's words: bytes, KiB or MiB. */
export function sizeLabel(bytes: number, t: Translate = english): string {
  if (bytes < 1024) return t("partsB.schemaForm.bytes", { n: bytes });
  if (bytes < 1024 * 1024)
    return t("partsB.schemaForm.kib", { n: Math.round(bytes / 1024) });
  const mib = new Intl.NumberFormat(intlLocale(), {
    maximumFractionDigits: 1,
  }).format(bytes / (1024 * 1024));
  return t("partsB.schemaForm.mib", { n: mib });
}

/** The name a downloaded file is saved under when none is known: the field's, with the reference's extension. */
export function fallbackFileName(field: string, ref: string): string {
  const extension = /\.([A-Za-z0-9]{1,10})$/.exec(ref.split(/[/?#]/).pop() ?? "");
  return extension ? `${field}.${extension[1]!.toLowerCase()}` : field;
}

/** Why a file cannot be offered, from the schema's limits, or null. A courtesy: the upload route is the judge. */
export function fileRefusal(
  file: { type: string; size: number },
  propriete: JsonSchema,
  t: Translate = english,
): string | null {
  const accepte = propriete["x-accept"];
  if (accepte && accepte.length > 0 && !accepte.includes(file.type)) {
    return t("partsB.schemaForm.typeRefused", { types: accepte.join(", ") });
  }
  const max = propriete["x-max-bytes"];
  if (max !== undefined && file.size > max) {
    return t("partsB.schemaForm.tooLarge", {
      size:
        max >= 1024
          ? t("partsB.schemaForm.kib", { n: Math.round(max / 1024) })
          : t("partsB.schemaForm.bytes", { n: max }),
    });
  }
  return null;
}

/**
 * A file the person uploads (`format: "asset"`, S42-13): the current one as a thumbnail, a file
 * input, and "Remove". The file goes to the field's `x-upload` as the raw body; the `ref` the
 * answer carries becomes the field's value, and the form's own Save writes it. Removing writes
 * `null`: an explicit "no file", not a field left out. When the field declares them (S95-21), its
 * `x-details` says when, by whom and how large the file in place is, and its `x-download` gets it back.
 */
function AssetField({
  id,
  propriete,
  value,
  disabled,
  describedBy,
  org,
  name,
  onChange,
}: {
  id: string;
  propriete: JsonSchema;
  value: unknown;
  disabled?: boolean;
  describedBy?: string;
  org?: string;
  /** The field's key: the name a downloaded file falls back to. */
  name: string;
  onChange: (value: unknown) => void;
}) {
  const { t } = useMessages();
  const [envoi, setEnvoi] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const path = uploadPath(propriete["x-upload"], org);
  const actuel = typeof value === "string" && value !== "" ? value : null;
  const detailsPath = assetPath(propriete["x-details"], org, actuel);
  const downloadPath = assetPath(propriete["x-download"], org, actuel);
  // What the extension says of the file in place; a read that fails shows nothing more, the field still works.
  const [details, setDetails] = useState<{
    path: string;
    of: SectionAssetDetails;
  } | null>(null);
  useEffect(() => {
    if (!detailsPath) return;
    let current = true;
    api.sectionAssetDetails(detailsPath).then(
      (of) => {
        if (current) setDetails({ path: detailsPath, of });
      },
      () => {
        if (current) setDetails(null);
      },
    );
    return () => {
      current = false;
    };
  }, [detailsPath]);
  const said = details && details.path === detailsPath ? details.of : null;
  // Only a same-origin served file is drawn; any other reference is shown as text, never loaded.
  const image = actuel ? safeAsset(actuel) : undefined;
  // A reference that is a digest says nothing to a person: the file's name while it is known, else that one is there.
  const digest = actuel ? /^[a-z]+:[0-9a-f]{64}(\.[a-z0-9]+)?$/.exec(actuel) : null;
  const [chosen, setChosen] = useState<{ ref: string; name: string } | null>(null);
  const known =
    chosen && chosen.ref === actuel
      ? chosen.name
      : typeof said?.name === "string" && said.name !== ""
        ? said.name
        : null;
  const named =
    known ??
    (digest
      ? t("partsB.schemaForm.fileInPlace", { kind: digest[1] ?? "" })
      : null);
  const uploaded = said ? uploadedLine(said, t) : null;

  async function download() {
    if (!downloadPath || !actuel) return;
    setErreur(null);
    try {
      const blob = await api.sectionFile(downloadPath);
      const link = window.document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = known ?? fallbackFileName(name, actuel);
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("partsB.schemaForm.downloadRefused"),
      );
    }
  }

  async function choose(file: File | undefined) {
    setErreur(null);
    if (!file || !path) return;
    const refusal = fileRefusal(file, propriete, t);
    if (refusal) return setErreur(refusal);
    setEnvoi(true);
    try {
      const { ref } = await api.sectionUpload(path, file);
      setChosen({ ref, name: file.name });
      onChange(ref);
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("partsB.schemaForm.uploadRefused"),
      );
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <div className="space-y-2" data-testid={`asset-${id}`}>
      {actuel &&
        (image ? (
          // A served file: `next/image` would add an optimiser in front of a same-origin asset.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={image}
            alt={t("partsB.schemaForm.currentFile")}
            className="h-10 w-auto max-w-40 rounded-control border border-line bg-surface-muted p-1"
          />
        ) : named ? (
          <p className="flex items-center gap-2 text-sm text-ink">
            <FileCheck2 aria-hidden className="size-4 shrink-0 text-ink-muted" />
            <span data-verbatim={known !== null || undefined} className="min-w-0 break-all">
              {named}
            </span>
          </p>
        ) : (
          <p className="break-all font-mono text-xs text-ink-muted">{actuel}</p>
        ))}
      {actuel && uploaded && (
        <p className="text-xs text-ink-muted" data-testid={`asset-details-${id}`}>
          {uploaded}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <input
          id={id}
          type="file"
          accept={propriete["x-accept"]?.join(",")}
          disabled={disabled || envoi || !path}
          aria-describedby={describedBy}
          // The browser's own control is bare text in its own language: the label below is the button one sees.
          className="peer sr-only"
          // The same file chosen twice must fire again.
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            void choose(file);
          }}
        />
        <label
          htmlFor={id}
          className={cn(
            buttonClasses("secondary", "sm"),
            "cursor-pointer peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-focus peer-disabled:pointer-events-none peer-disabled:opacity-50",
          )}
        >
          {t(actuel ? "partsB.schemaForm.replaceFile" : "partsB.schemaForm.chooseFile")}
        </label>
        {actuel && (
          <Button
            size="sm"
            tone="default"
            type="button"
            disabled={disabled || envoi}
            onClick={() => onChange(null)}
          >
            {t("partsB.schemaForm.remove")}
          </Button>
        )}
        {actuel && downloadPath && (
          <Button
            size="sm"
            tone="default"
            type="button"
            disabled={envoi}
            onClick={() => void download()}
          >
            <Download aria-hidden className="size-4" />
            {t("partsB.schemaForm.download")}
          </Button>
        )}
        {envoi && (
          <span className="text-xs text-ink-muted">
            {t("partsB.schemaForm.uploading")}
          </span>
        )}
      </div>
      {erreur && (
        <p className="text-xs text-danger-text" role="alert">
          {erreur}
        </p>
      )}
    </div>
  );
}

/** "Uploaded on <date> by <who> · <size>", from what the extension said of the file in place (S95-21). */
function uploadedLine(said: SectionAssetDetails, t: Translate): string | null {
  const moment = new Date(said.uploaded_at);
  const parts: string[] = [];
  if (!Number.isNaN(moment.getTime())) {
    const date = new Intl.DateTimeFormat(intlLocale(), {
      dateStyle: "long",
      timeStyle: "short",
    }).format(moment);
    parts.push(
      typeof said.uploaded_by === "string" && said.uploaded_by !== ""
        ? t("partsB.schemaForm.uploadedBy", { date, who: said.uploaded_by })
        : t("partsB.schemaForm.uploadedOn", { date }),
    );
  }
  if (Number.isFinite(said.bytes) && said.bytes >= 0)
    parts.push(sizeLabel(said.bytes, t));
  return parts.length > 0 ? parts.join(" · ") : null;
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { FieldHelp } from "@/components/info-tip";
import { docLink, type JsonSchema } from "@/components/schema-form";
import { Button } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import type { OrgConnector } from "@/lib/types";

/** One thing a plugin server still needs before it can start. */
export type ConfigurationGap = {
  field: string;
  label: string;
  /** A secret is sealed, not typed in the settings form. */
  secret: boolean;
  help?: string;
  link?: { href: string; label: string };
  /** The plugin's description of the field: behind an (i), with the page where the value is found (S91-34). */
  description?: string;
};

function emptyValue(value: unknown): boolean {
  if (value === undefined || value === null || value === "") return true;
  if (Array.isArray(value)) return value.length === 0;
  return typeof value === "object" && Object.keys(value).length === 0;
}

/** A required field with no value, and whether a person has to give it: the form fills in what the schema fixes. */
type Missing = { path: string; property?: JsonSchema; given: boolean };

function missingIn(
  schema: JsonSchema,
  values: Record<string, unknown>,
  skip: ReadonlySet<string>,
  at = "",
): Missing[] {
  return (schema.required ?? []).flatMap((field): Missing[] => {
    if (at === "" && skip.has(field)) return [];
    const property = schema.properties?.[field];
    const value = values[field];
    const path = `${at}${field}`;
    if (property?.type === "object" && property.properties) {
      const inner = emptyValue(value) ? {} : (value as Record<string, unknown>);
      const found = missingIn(property, inner, skip, `${path}.`);
      if (found.length > 0) return found;
    }
    if (!emptyValue(value)) return [];
    const fixed =
      property?.const !== undefined || property?.default !== undefined;
    return [{ path, property, given: !fixed }];
  });
}

/**
 * What a plugin server's configuration still lacks: a required setting left empty, by its own name when it is a
 * field of an object (`client id`, not `user consent`), or a secret with no sealed value and no reference, the one a
 * setting refers to included. A field the schema fixes or proposes is named only when nothing else is missing:
 * the form fills it in, and saving is enough. Empty for any other connector.
 */
export function configurationGaps(instance: OrgConnector): ConfigurationGap[] {
  const server = instance.server;
  if (!server) return [];
  const schema = server.config_schema as JsonSchema;
  const secrets = new Set(server.secret_fields);
  const state = new Map((instance.secrets ?? []).map((s) => [s.field, s]));
  const settings = missingIn(schema, instance.config ?? {}, secrets);
  const gaps: ConfigurationGap[] = [];
  const toGive = settings.filter((s) => s.given);
  const unset = (field: string) => {
    const set = state.get(field);
    return !set || (set.source !== "reference" && set.version == null);
  };
  const sealed = (schema.required ?? []).filter(
    (field) => secrets.has(field) && unset(field),
  );
  // A secret a setting refers to (`client_secret_ref`): known by its state, not by the schema. A leading `_` is the
  // platform's own token.
  const referred = [...state.keys()].filter(
    (field) => !secrets.has(field) && !field.startsWith("_") && unset(field),
  );
  const nothingToGive = toGive.length + sealed.length + referred.length === 0;
  const named = new Map<string, Omit<Missing, "given"> & { secret: boolean }>();
  for (const { path, property } of nothingToGive ? settings : toGive)
    named.set(path, { path, property, secret: false });
  for (const field of sealed)
    named.set(field, {
      path: field,
      property: schema.properties?.[field],
      secret: true,
    });
  for (const field of referred)
    named.set(field, { path: field, secret: true });
  // In the schema's order, then the secrets it does not name.
  const order = schema.required ?? [];
  const rank = (path: string) => {
    const at = order.indexOf(path.split(".")[0] ?? path);
    return at < 0 ? order.length : at;
  };
  for (const { path, property, secret } of [...named.values()].sort(
    (a, b) => rank(a.path) - rank(b.path),
  )) {
    const help =
      typeof property?.["x-help"] === "string" ? property["x-help"].trim() : "";
    const link = docLink(property?.["x-link"]);
    const description = property?.description?.trim() ?? "";
    gaps.push({
      field: path,
      label:
        property?.title ?? (path.split(".").at(-1) ?? path).replaceAll("_", " "),
      secret,
      ...(help ? { help } : {}),
      ...(description ? { description } : {}),
      ...(link ? { link } : {}),
    });
  }
  return gaps;
}

/** A plugin's server that is deployed and was asked before it was ready (S100-21): the API says so in `last_error`. */
export function serverIsStarting(instance: OrgConnector): boolean {
  return (
    !!instance.server && instance.status === "deployed" && !!instance.last_error
  );
}

/** The step left to do when a plugin's server does not answer yet, in words; null when it is a failure. */
export function whatItWaitsFor(
  instance: OrgConnector,
  t: ReturnType<typeof useMessages>["t"],
): string | null {
  const gaps = configurationGaps(instance);
  if (gaps.length > 0)
    return t("admin.connectors.needed.give", {
      fields: gaps.map((gap) => gap.label).join(", "),
    });
  return serverIsStarting(instance)
    ? t("admin.connectors.detail.starting")
    : null;
}

/** What a plugin server lacks, named field by field, with the way to fill it in (not the API's raw error). */
export function ConfigurationNeeded({
  instance,
  gaps,
  onConfigure,
}: {
  instance: OrgConnector;
  gaps: ConfigurationGap[];
  onConfigure: () => void;
}) {
  const { t } = useMessages();
  return (
    <div
      role="status"
      className="space-y-2 rounded border border-waiting-line bg-waiting-soft p-3"
      data-testid={`configuration-needed-${instance.name}`}
    >
      <h3 className="text-sm font-medium">
        {t("admin.connectors.needed.title")}
      </h3>
      <p className="text-xs text-ink-muted">
        {t("admin.connectors.needed.intro")}
      </p>
      <ul className="space-y-1">
        {gaps.map((gap) => (
          <li key={gap.field} data-testid={`gap-${gap.field}`}>
            <span className="font-medium">{gap.label}</span>{" "}
            <FieldHelp label={gap.label} description={gap.description} link={gap.link} />
            {gap.secret && (
              <span className="ml-2 text-xs text-ink-muted">
                {t("admin.connectors.needed.secret")}
              </span>
            )}
            {gap.help && <p className="text-xs text-ink-muted">{gap.help}</p>}
          </li>
        ))}
      </ul>
      <Button size="sm" tone="primary" onClick={onConfigure}>
        {t("admin.connectors.needed.configure")}
      </Button>
    </div>
  );
}

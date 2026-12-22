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

/**
 * The required fields of a plugin server's schema that are still missing: a setting left empty in the
 * connector's configuration, or a secret with no sealed value and no reference. Empty for any other connector.
 */
export function configurationGaps(instance: OrgConnector): ConfigurationGap[] {
  const server = instance.server;
  if (!server) return [];
  const schema = server.config_schema as JsonSchema;
  const secrets = new Set(server.secret_fields);
  const state = new Map((instance.secrets ?? []).map((s) => [s.field, s]));
  const gaps: ConfigurationGap[] = [];
  for (const field of schema.required ?? []) {
    const secret = secrets.has(field);
    if (secret) {
      const set = state.get(field);
      if (set && (set.source === "reference" || set.version != null)) continue;
    } else if (!emptyValue(instance.config?.[field])) continue;
    const property = schema.properties?.[field];
    const help =
      typeof property?.["x-help"] === "string" ? property["x-help"].trim() : "";
    const link = docLink(property?.["x-link"]);
    const description = property?.description?.trim() ?? "";
    gaps.push({
      field,
      label: property?.title ?? field.replaceAll("_", " "),
      secret,
      ...(help ? { help } : {}),
      ...(description ? { description } : {}),
      ...(link ? { link } : {}),
    });
  }
  return gaps;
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

// SPDX-License-Identifier: Apache-2.0
"use client";

import { CopyButton, TipAlign } from "@/components/ask/message-actions";
import { CopyableValue } from "@/components/admin/copyable-value";
import { resolveRef, type JsonSchema } from "@/components/schema-form";
import { Badge, Code, Disclosure } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

const MAPPING_SHOWN = 8;

/** True for a value that is a URL or a long unbroken token: something to copy rather than read. */
function copyable(prop: JsonSchema, text: string): boolean {
  return (
    /^https?:\/\//.test(text) ||
    prop.format === "uri" ||
    (!/\s/.test(text) && text.length >= 24)
  );
}

/**
 * One value of a form block, read-only (the Identity page's summary). A password is never shown, a long
 * certificate shows its first line and its length, a mapping one row per entry, a URL is copyable.
 */
export function SchemaValue({
  prop,
  value,
  label,
  root,
}: {
  prop: JsonSchema;
  value: unknown;
  /** The field's label, naming its copy button. */
  label: string;
  /** The form's root schema, to follow `$ref`. */
  root: JsonSchema;
}) {
  const { t } = useMessages();
  const node = resolveRef(prop, root);
  const muted = (text: string) => (
    <span className="text-ink-muted">{text}</span>
  );

  if (node.format === "password") return muted(t("admin.identity.writeOnly"));
  if (value === undefined || value === null || value === "") return muted("—");

  if (typeof value === "boolean")
    return (
      <Badge tone={value ? "ok" : "neutral"}>
        {value ? t("admin.identity.yes") : t("admin.identity.no")}
      </Badge>
    );

  if (Array.isArray(value))
    return value.length === 0 ? (
      muted("—")
    ) : (
      <span className="flex flex-wrap gap-1">
        {value.map((item, index) => (
          <Code key={`${String(item)}-${index}`} data-verbatim>
            {String(item)}
          </Code>
        ))}
      </span>
    );

  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return muted("—");
    const row = ([from, to]: [string, unknown]) => (
      <li key={from} className="flex flex-wrap items-center gap-1.5">
        <Code data-verbatim>{from}</Code>
        <span aria-hidden className="text-ink-muted">
          →
        </span>
        <Badge tone="neutral">{String(to)}</Badge>
      </li>
    );
    const rest = entries.slice(MAPPING_SHOWN);
    return (
      <div className="space-y-1.5">
        <ul className="space-y-1.5">
          {entries.slice(0, MAPPING_SHOWN).map(row)}
        </ul>
        {rest.length > 0 && (
          <Disclosure title={t("admin.identity.more", { n: rest.length })}>
            <ul className="space-y-1.5">{rest.map(row)}</ul>
          </Disclosure>
        )}
      </div>
    );
  }

  const text = String(value);
  if (node.format === "multiline") {
    const lines = text.split("\n");
    return (
      <span className="inline-flex min-w-0 max-w-full items-center gap-2">
        <Code className="min-w-0 truncate" data-verbatim>
          {lines[0]}
        </Code>
        <span className="text-xs whitespace-nowrap text-ink-muted">
          {t("admin.identity.lines", { n: lines.length })}
        </span>
        <TipAlign.Provider value="end">
          <CopyButton text={text} label={t("admin.identity.copy", { label })} />
        </TipAlign.Provider>
      </span>
    );
  }
  if (Array.isArray(node.enum)) return <Badge tone="neutral">{text}</Badge>;
  if (copyable(node, text)) return <CopyableValue value={text} label={label} />;
  return <span className="text-sm [overflow-wrap:anywhere]">{text}</span>;
}

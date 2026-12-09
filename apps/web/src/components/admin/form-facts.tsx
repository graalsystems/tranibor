// SPDX-License-Identifier: Apache-2.0
"use client";

import { CopyableValue } from "@/components/admin/copyable-value";
import { SchemaValue } from "@/components/admin/schema-value";
import { Badge } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { shownFacts } from "@/lib/identity";
import type { AdminFact } from "@/lib/types";

/** One fact's value, drawn by its declared format (`text` when none). */
export function FactValue({
  fact,
  value,
}: {
  fact: AdminFact;
  value: unknown;
}) {
  const { t } = useMessages();
  const text = String(value);
  switch (fact.format) {
    case "state":
      if (text === "set")
        return <Badge tone="ok">{t("admin.instanceIdentity.value.set")}</Badge>;
      if (text === "missing")
        return (
          <Badge tone="danger">{t("admin.instanceIdentity.missing")}</Badge>
        );
      return <Badge tone="neutral">{text}</Badge>;
    case "url":
    case "code":
      return <CopyableValue value={text} label={fact.label} />;
    default:
      return (
        <SchemaValue
          prop={{ type: "string" }}
          root={{}}
          value={value}
          label={fact.label}
        />
      );
  }
}

/**
 * The read-only values a form block declares as `facts` (#2955): what the identity provider must be told,
 * the state of a write-only secret. Read from the form's own read, never written back.
 */
export function FormFacts({
  facts,
  values,
}: {
  facts: readonly AdminFact[] | undefined;
  values: Record<string, unknown> | undefined;
}) {
  const { t } = useMessages();
  const shown = shownFacts(facts, values);
  if (shown.length === 0) return null;
  return (
    <dl
      aria-label={t("admin.sectionBlocks.facts")}
      className="mb-3 divide-y divide-line rounded-md bg-surface-sunken px-3 py-1 text-sm"
    >
      {shown.map((fact) => (
        <div
          key={fact.key}
          className="grid gap-1 py-2 sm:grid-cols-[minmax(9rem,14rem)_minmax(0,1fr)] sm:gap-4"
        >
          <dt className="text-ink-muted">
            {fact.label}
            {fact.description && (
              <span className="block text-xs">{fact.description}</span>
            )}
          </dt>
          <dd className="min-w-0">
            <FactValue fact={fact} value={values?.[fact.key]} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

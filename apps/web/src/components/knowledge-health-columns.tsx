// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The two measures a list of knowledge bases shows (S88-23): the base's health, as its own page's banner
 * reads it, and whether its search finds the documents its eval set expects. Shared by the organisation's
 * registry and a project's knowledge page, with the filter that keeps the bases that need a person.
 */
import type { DataColumn } from "@/components/data-table";
import { Badge, buttonClasses } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { healthBadge, searchQuality } from "@/lib/knowledge";
import type { KnowledgeBase } from "@/lib/types";

type Translate = (key: MessageKey) => string;

export function healthColumns(t: Translate): DataColumn<KnowledgeBase>[] {
  return [
    {
      key: "health",
      header: t("shell.knowledge.health"),
      cell: (base) => {
        const health = healthBadge(base);
        return (
          <span title={health.title} data-testid={`health-of-${base.slug}`}>
            <Badge tone={health.tone}>{health.label}</Badge>
            {health.wrong.length > 0 && (
              <span className="mt-1 block text-xs text-ink-muted">
                {health.wrong.join(" · ")}
              </span>
            )}
          </span>
        );
      },
      sortValue: (base) => healthBadge(base).rank,
    },
    {
      key: "quality",
      header: t("shell.knowledge.quality"),
      cell: (base) => {
        const quality = searchQuality(base);
        return (
          <span
            title={quality.title}
            className="text-xs"
            data-testid={`quality-of-${base.slug}`}
          >
            {quality.tone ? (
              <Badge tone={quality.tone}>{quality.label}</Badge>
            ) : (
              <span
                className={
                  quality.recall === null ? "text-ink-muted" : "tabular-nums"
                }
              >
                {quality.label}
              </span>
            )}
          </span>
        );
      },
      sortValue: (base) => searchQuality(base).recall,
    },
  ];
}

/** Keeps the bases whose health needs a person; shown only when there is one, or while it filters. */
export function AttentionFilter({
  bases,
  pressed,
  onChange,
}: {
  bases: readonly KnowledgeBase[];
  pressed: boolean;
  onChange: (pressed: boolean) => void;
}) {
  const { t } = useMessages();
  const waiting = bases.filter((base) => healthBadge(base).attention).length;
  if (!waiting && !pressed) return null;
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={() => onChange(!pressed)}
      className={buttonClasses(pressed ? "primary" : "ghost", "sm")}
    >
      {t("shell.knowledge.filterAttention", { count: waiting })}
    </button>
  );
}

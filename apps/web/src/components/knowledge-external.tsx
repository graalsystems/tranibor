// SPDX-License-Identifier: Apache-2.0
"use client";

import { Database, Search } from "lucide-react";
import { useState } from "react";
import { KnowledgeIndexFields } from "@/components/knowledge-index-fields";
import { KnowledgeSearch } from "@/components/knowledge-search";
import { Alert, Card, ErrorNote, buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import {
  externalStatsOf,
  indexConfigOf,
  indexFieldsOf,
  type IndexFields,
} from "@/lib/knowledge";
import type { KnowledgeBase } from "@/lib/types";

/** `a, b` for a list, or the word for "all"/"none" when it is empty. */
function listOr(list: readonly string[] | undefined, empty: string): string {
  return list && list.length > 0 ? list.join(", ") : empty;
}

/**
 * An external base (ADR 0291): where it points, what the index says it holds, a search, and, for those who
 * may widen the base's reach, the connector and configuration to edit. It has no upload, source, reindex,
 * distillation or eval set: those controls are not offered (the API refuses them with a reason).
 */
export function KnowledgeExternal({
  org,
  base,
  canEdit,
  onChange,
}: {
  org: string;
  base: KnowledgeBase;
  /** `can.widen`: pointing the base at another index widens what it may show, like its reach. */
  canEdit: boolean;
  onChange: () => void;
}) {
  const { t } = useMessages();
  const stats = externalStatsOf(base);
  const config = base.index_config;
  const [fields, setFields] = useState<IndexFields>(() => indexFieldsOf(base));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  async function save() {
    setError(null);
    setSaved(false);
    setBusy(true);
    try {
      await api.updateKnowledgeBase(org, base.slug, {
        index_connector: fields.connector,
        index_config: indexConfigOf(fields),
      });
      setSaved(true);
      onChange();
    } catch (cause) {
      // The API's own reason, as it gives it (a missing right, an unknown connector).
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.Refused"),
      );
    } finally {
      setBusy(false);
    }
  }
  const unknown = t("partsA.knowledgeExternal.unknown");
  return (
    <>
      <Card
        title={t("partsA.knowledgeExternal.title")}
        icon={Database}
        data-testid="knowledge-external"
      >
        <div className="space-y-4 text-sm">
          <p>{t("partsA.knowledgeExternal.intro")}</p>
          <p
            className="text-xs text-ink-muted"
            data-testid="external-no-controls"
          >
            {t("partsA.knowledgeExternal.noControls")}
          </p>
          <div className="grid gap-6 md:grid-cols-2">
            <section className="space-y-2" data-testid="external-points-at">
              <h3 className="text-xs font-medium text-ink-muted">
                {t("partsA.knowledgeExternal.whereTitle")}
              </h3>
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                <dt className="text-ink-muted">
                  {t("partsA.knowledgeExternal.connector")}
                </dt>
                <dd className="font-mono text-xs">
                  {base.index_connector ?? "—"}
                </dd>
                <dt className="text-ink-muted">
                  {t("partsA.knowledgeExternal.project")}
                </dt>
                <dd className="font-mono text-xs">{config?.project ?? "—"}</dd>
                <dt className="text-ink-muted">
                  {t("partsA.knowledgeExternal.sources")}
                </dt>
                <dd className="font-mono text-xs">
                  {listOr(config?.sources, t("partsA.knowledgeExternal.all"))}
                </dd>
                <dt className="text-ink-muted">
                  {t("partsA.knowledgeExternal.containers")}
                </dt>
                <dd className="font-mono text-xs">
                  {listOr(
                    config?.containers,
                    t("partsA.knowledgeExternal.all"),
                  )}
                </dd>
                <dt className="text-ink-muted">
                  {t("partsA.knowledgeExternal.everyone")}
                </dt>
                <dd className="font-mono text-xs">
                  {config?.everyone_principal ||
                    t("partsA.knowledgeExternal.none")}
                </dd>
              </dl>
            </section>
            <section className="space-y-2" data-testid="external-stats">
              <h3 className="text-xs font-medium text-ink-muted">
                {t("partsA.knowledgeExternal.statsTitle")}
              </h3>
              {stats?.error ? (
                <Alert tone="danger">
                  <span data-testid="external-error">
                    {t("partsA.knowledgeExternal.error", {
                      error: stats.error,
                    })}
                  </span>
                </Alert>
              ) : (
                <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                  <dt className="text-ink-muted">
                    {t("partsA.knowledgeExternal.documents")}
                  </dt>
                  <dd data-testid="external-documents">
                    {stats ? stats.documents : unknown}
                  </dd>
                  <dt className="text-ink-muted">
                    {t("partsA.knowledgeExternal.sections")}
                  </dt>
                  <dd data-testid="external-sections">
                    {stats ? stats.sections : unknown}
                  </dd>
                  <dt className="text-ink-muted">
                    {t("partsA.knowledgeExternal.restricted")}
                  </dt>
                  <dd data-testid="external-restricted">
                    {stats?.restricted_documents ?? unknown}
                  </dd>
                  <dt className="text-ink-muted">
                    {t("partsA.knowledgeExternal.lastIngest")}
                  </dt>
                  <dd data-testid="external-last-ingest">
                    {stats?.last_ingest_at
                      ? relative(stats.last_ingest_at)
                      : stats
                        ? t("partsA.knowledgeExternal.never")
                        : unknown}
                  </dd>
                </dl>
              )}
            </section>
          </div>
          {canEdit ? (
            <form
              className="space-y-3 border-t border-line pt-3"
              aria-label={t("partsA.knowledgeExternal.editTitle")}
              onSubmit={(event) => {
                event.preventDefault();
                void save();
              }}
            >
              <h3 className="text-xs font-medium text-ink-muted">
                {t("partsA.knowledgeExternal.editTitle")}
              </h3>
              <KnowledgeIndexFields
                org={org}
                value={fields}
                onChange={(next) => {
                  setSaved(false);
                  setFields(next);
                }}
                disabled={busy}
              />
              <div className="flex items-center gap-3">
                <button
                  type="submit"
                  className={buttonClasses("secondary", "sm")}
                  disabled={busy || !fields.connector || !fields.project.trim()}
                >
                  {t("partsA.knowledgeExternal.save")}
                </button>
                {saved && (
                  <span role="status" className="text-xs">
                    {t("partsA.knowledgeExternal.saved")}
                  </span>
                )}
              </div>
              {error && <ErrorNote>{error}</ErrorNote>}
            </form>
          ) : (
            <p
              className="border-t border-line pt-3 text-xs text-ink-muted"
              data-testid="external-read-only"
            >
              {t("partsA.knowledgeExternal.readOnly")}
            </p>
          )}
        </div>
      </Card>
      <Card title={t("partsA.knowledgeIndex.search")} icon={Search}>
        <KnowledgeSearch org={org} slug={base.slug} onSearched={onChange} />
      </Card>
    </>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { KnowledgeLanguage } from "@/components/knowledge-language";
import { KnowledgeSearch } from "@/components/knowledge-search";
import {
  Alert,
  Card,
  ErrorNote,
  Textarea,
  buttonClasses,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  formatEvalSet,
  parseEvalSet,
  recallLabel,
  searchModeLabel,
} from "@/lib/knowledge";
import type { KnowledgeBase } from "@/lib/types";

/**
 * An `index` knowledge base (ADR 0051): how it ranks here, a search that cites, and its eval set —
 * questions, the documents and optionally the section expected to answer them — with the recall@5, the
 * first hit's precision and the sections found it last measured.
 */
export function KnowledgeIndex({
  org,
  base,
  onChange,
  canEdit = true,
}: {
  org: string;
  base: KnowledgeBase;
  onChange: () => void;
  /** `can.edit` of the base (S42-11): search stays open to readers, reindexing and the eval set do not. */
  canEdit?: boolean;
}) {
  const [evalText, setEvalText] = useState(() => formatEvalSet(base.eval_set));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { t } = useMessages();
  async function act(gesture: () => Promise<unknown>) {
    setError(null);
    setBusy(true);
    try {
      await gesture();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.refused"),
      );
    } finally {
      setBusy(false);
    }
    onChange();
  }
  const index = base.index;
  const evaluation = base.eval_result;
  return (
    <>
      <Card
        title={t("partsA.knowledgeIndex.title")}
        action={
          canEdit ? (
            <button
              type="button"
              className={buttonClasses("ghost", "sm")}
              disabled={busy}
              onClick={() =>
                void act(() => api.reindexKnowledgeBase(org, base.slug))
              }
            >
              {t("partsA.knowledgeIndex.reindex")}
            </button>
          ) : undefined
        }
      >
        <div className="space-y-3 text-sm">
          <p data-testid="knowledge-index-state">
            {index
              ? t("partsA.knowledgeIndex.state", {
                  documents: index.documents ?? 0,
                  chunks: index.chunks ?? 0,
                  mode: searchModeLabel(index.mode),
                })
              : t("partsA.knowledgeIndex.notIndexed")}
          </p>
          {index?.embedding_refusal && (
            <Alert tone="warn">
              <span data-testid="knowledge-embedding-refused">
                {t("partsA.knowledgeIndex.embeddingRefused", {
                  reason: index.embedding_refusal,
                })}
              </span>
            </Alert>
          )}
          {(base.documents_by_status?.index_failed ?? 0) > 0 && (
            <Alert tone="warn">
              <span data-testid="knowledge-index-failed">
                {t("partsA.knowledgeIndex.indexFailed", {
                  count: base.documents_by_status?.index_failed ?? 0,
                })}
              </span>
            </Alert>
          )}
          {index?.to_reindex && (
            <Alert tone="warn">
              <span data-testid="knowledge-to-reindex">
                {t("partsA.knowledgeIndex.toReindex")}
              </span>
            </Alert>
          )}
          <KnowledgeLanguage
            org={org}
            base={base}
            canEdit={canEdit}
            onChange={onChange}
          />
          <KnowledgeSearch org={org} slug={base.slug} onSearched={onChange} />
        </div>
      </Card>
      <Card title={t("partsA.knowledgeIndex.evalSet")}>
        <div className="space-y-2 text-sm">
          {evaluation?.passages === 0 && (
            <Alert tone="warn">
              <span data-testid="knowledge-no-passages">
                {t("partsA.knowledgeIndex.noPassages")}
              </span>
            </Alert>
          )}
          <p data-testid="knowledge-recall">
            {t("partsA.knowledgeIndex.recall", { k: evaluation?.k ?? 5 })}{" "}
            <strong>{recallLabel(evaluation?.recall)}</strong>
            {evaluation?.hit_at_1 != null && (
              <>
                {" "}
                · {t("partsA.knowledgeIndex.firstHit")}{" "}
                <strong>{recallLabel(evaluation.hit_at_1)}</strong>
              </>
            )}
            {evaluation?.section_recall != null && (
              <>
                {" "}
                · {t("partsA.knowledgeIndex.rightSection")}{" "}
                <strong>{recallLabel(evaluation.section_recall)}</strong>
              </>
            )}
            {evaluation?.ran_at && (
              <span className="text-xs text-ink-muted">
                {" "}
                · {evaluation.mode} ·{" "}
                {evaluation.ran_at.slice(0, 16).replace("T", " ")}
              </span>
            )}
          </p>
          {evaluation?.cases && (
            <ul className="text-xs">
              {evaluation.cases.map((c, n) => (
                <li key={n}>
                  {(c.found ?? []).length === (c.expected ?? []).length
                    ? "✓"
                    : "✗"}{" "}
                  {c.question}{" "}
                  <span className="text-ink-muted">
                    {t("partsA.knowledgeIndex.expected", {
                      documents: (c.expected ?? []).join(", "),
                    })}
                    {c.section && (
                      <>
                        {" "}
                        § {c.section} (
                        {c.section_found
                          ? t("partsA.knowledgeIndex.found")
                          : t("partsA.knowledgeIndex.notFound")}
                        )
                      </>
                    )}
                    {t("partsA.knowledgeIndex.got", {
                      documents:
                        (c.returned ?? []).join(", ") ||
                        t("partsA.knowledgeIndex.gotNothing"),
                    })}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("partsA.knowledgeIndex.help")}
            </span>
            <Textarea
              aria-label={t("partsA.knowledgeIndex.evalSet")}
              rows={5}
              value={evalText}
              readOnly={!canEdit}
              onChange={(e) => setEvalText(e.target.value)}
            />
          </label>
          {canEdit && (
            <div className="flex gap-2">
              <button
                type="button"
                className={buttonClasses("secondary", "sm")}
                disabled={busy}
                onClick={() =>
                  void act(() =>
                    api.putKnowledgeEvalSet(
                      org,
                      base.slug,
                      parseEvalSet(evalText),
                    ),
                  )
                }
              >
                {t("partsA.knowledgeIndex.save")}
              </button>
              <button
                type="button"
                className={buttonClasses("primary", "sm")}
                disabled={busy}
                onClick={() =>
                  void act(() => api.runKnowledgeEval(org, base.slug))
                }
              >
                {t("partsA.knowledgeIndex.measure")}
              </button>
            </div>
          )}
          {error && <ErrorNote>{error}</ErrorNote>}
        </div>
      </Card>
    </>
  );
}

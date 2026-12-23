// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect, useState } from "react";
import {
  Card,
  ErrorNote,
  Field,
  Input,
  Select,
  buttonClasses,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type {
  KnowledgeBase,
  KnowledgeDocument,
  KnowledgeOcrEstimate,
} from "@/lib/types";

/** The platform's own OCR model: in the API's image, sends nothing anywhere, costs nothing (ADR 0354). */
export const LOCAL_OCR_MODEL = "local/tesseract";

/** The models that may read pages: the local one, then the catalogue's models enabled for `ocr`. */
export function useOcrModels(org: string): string[] {
  const [models, setModels] = useState<string[]>([LOCAL_OCR_MODEL]);
  useEffect(() => {
    let live = true;
    api
      .usableModels(org, { usage: "ocr" })
      .then((rows) => {
        if (!live) return;
        const names = rows
          .map((row) => row.model_name)
          .filter((name) => name !== LOCAL_OCR_MODEL);
        setModels([LOCAL_OCR_MODEL, ...names]);
      })
      .catch(() => undefined); // the local model stays offered
    return () => {
      live = false;
    };
  }, [org]);
  return models;
}

function usd(value: number): string {
  return `$${value.toFixed(value > 0 && value < 0.01 ? 4 : 2)}`;
}

/**
 * OCR on a built-in base (ADR 0354): off by default; turned on, the pages of a PDF without a text layer are
 * read by the chosen model, within a cap of pages per document and a budget of the month. The estimate says
 * what turning it on, or changing the model, would read and cost before anything is spent. Not offered for an
 * external base, which reads no file.
 */
export function KnowledgeOcr({
  org,
  base,
  canEdit,
  onChange,
}: {
  org: string;
  base: KnowledgeBase;
  canEdit: boolean;
  onChange: () => void;
}) {
  const { t } = useMessages();
  const models = useOcrModels(org);
  const current = base.ocr;
  const [enabled, setEnabled] = useState(current?.enabled ?? false);
  const [model, setModel] = useState(current?.model ?? LOCAL_OCR_MODEL);
  const [pages, setPages] = useState(
    String(current?.max_pages_per_document ?? 200),
  );
  const [budget, setBudget] = useState(
    String(current?.max_usd_per_month ?? 5),
  );
  const [estimate, setEstimate] = useState<KnowledgeOcrEstimate | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  if (!current) return null;
  const choices = models.includes(model) ? models : [...models, model];
  const changed =
    enabled !== current.enabled ||
    model !== current.model ||
    Number(pages) !== current.max_pages_per_document ||
    Number(budget) !== current.max_usd_per_month;

  async function run(action: () => Promise<void>) {
    setError(null);
    setBusy(true);
    try {
      await action();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.refused"),
      );
    } finally {
      setBusy(false);
    }
  }
  const askEstimate = () =>
    run(async () =>
      setEstimate(await api.estimateKnowledgeOcr(org, base.slug, model)),
    );
  const save = () =>
    run(async () => {
      await api.updateKnowledgeBase(org, base.slug, {
        ocr: {
          enabled,
          model,
          max_pages_per_document: Number(pages),
          max_usd_per_month: Number(budget),
        },
      });
      setSaved(true);
      onChange();
    });

  return (
    <Card title={t("partsA.knowledgeOcr.title")}>
      <div className="space-y-3 text-sm" data-testid="knowledge-ocr">
        <p className="text-xs text-ink-muted">
          {t("partsA.knowledgeOcr.help")}
        </p>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={enabled}
            disabled={!canEdit || busy}
            onChange={(e) => {
              setSaved(false);
              setEnabled(e.target.checked);
            }}
          />
          <span>{t("partsA.knowledgeOcr.enabled")}</span>
        </label>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field
            label={t("partsA.knowledgeOcr.model")}
            hint={
              model === LOCAL_OCR_MODEL
                ? t("partsA.knowledgeOcr.localHint")
                : t("partsA.knowledgeOcr.gatewayHint")
            }
          >
            {(props) => (
              <Select
                {...props}
                value={model}
                disabled={!canEdit || busy}
                onChange={(e) => {
                  setSaved(false);
                  setEstimate(null);
                  setModel(e.target.value);
                }}
              >
                {choices.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label={t("partsA.knowledgeOcr.maxPages")}>
            {(props) => (
              <Input
                {...props}
                type="number"
                min={1}
                max={2000}
                value={pages}
                disabled={!canEdit || busy}
                onChange={(e) => setPages(e.target.value)}
              />
            )}
          </Field>
          <Field label={t("partsA.knowledgeOcr.maxUsd")}>
            {(props) => (
              <Input
                {...props}
                type="number"
                min={0}
                step="0.5"
                value={budget}
                disabled={!canEdit || busy}
                onChange={(e) => setBudget(e.target.value)}
              />
            )}
          </Field>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={buttonClasses("ghost", "sm")}
            disabled={busy}
            onClick={() => void askEstimate()}
          >
            {t("partsA.knowledgeOcr.estimate")}
          </button>
          {canEdit && changed && (
            <button
              type="button"
              className={buttonClasses("secondary", "sm")}
              disabled={busy}
              onClick={() => void save()}
            >
              {t("partsA.knowledgeOcr.save")}
            </button>
          )}
        </div>
        {estimate && (
          <p role="status" data-testid="knowledge-ocr-estimate">
            {t("partsA.knowledgeOcr.estimated", {
              pages: estimate.pages,
              documents: estimate.documents,
              cached: estimate.pages_cached,
              over: estimate.pages_over_cap,
              cost: usd(estimate.cost_usd),
              model: estimate.model,
            })}
          </p>
        )}
        {saved && (
          <p role="status" className="text-xs">
            {t("partsA.knowledgeOcr.saved")}
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

/** Pages 2-4, 7: the pages of a list, ranges joined. */
export function pageRanges(pages: number[]): string {
  const parts: [number, number][] = [];
  for (const page of [...pages].sort((a, b) => a - b)) {
    const last = parts.at(-1);
    if (last && page === last[1] + 1) last[1] = page;
    else parts.push([page, page]);
  }
  return parts
    .map(([start, end]) => (start === end ? `${start}` : `${start}-${end}`))
    .join(", ");
}

/**
 * What OCR did for one document: which pages were read and by which model, which stayed unread, and, for
 * an editor, reading them again with another model (kept for this document until put back to the base's).
 */
export function KnowledgeDocumentOcrLine({
  org,
  slug,
  document,
  canEdit,
  onChange,
}: {
  org: string;
  slug: string;
  document: KnowledgeDocument;
  canEdit: boolean;
  onChange: () => void;
}) {
  const { t } = useMessages();
  const models = useOcrModels(org);
  const ocr = document.ocr;
  const override = ocr?.model_override ?? null;
  const [chosen, setChosen] = useState(override ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!ocr || (!ocr.total_pages && !override)) return null;
  const byModel = new Map<string, number[]>();
  for (const read of ocr.pages ?? []) {
    const key = `${read.model} ${read.version}`;
    byModel.set(key, [...(byModel.get(key) ?? []), read.page]);
  }
  async function readAgain() {
    setError(null);
    setBusy(true);
    try {
      await api.convertKnowledgeDocument(org, slug, document.id, {
        ocr_model: chosen || null,
      });
      onChange();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.refused"),
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="space-y-1 text-xs" data-testid="knowledge-document-ocr">
      {[...byModel].map(([model, pages]) => (
        <p key={model}>
          {t("partsA.knowledgeOcr.readBy", {
            pages: pageRanges(pages),
            total: ocr.total_pages,
            model,
          })}
        </p>
      ))}
      {(ocr.unread_pages ?? []).length > 0 && (
        <p className="text-ink-muted">
          {t("partsA.knowledgeOcr.unread", {
            pages: pageRanges(ocr.unread_pages ?? []),
          })}
        </p>
      )}
      {canEdit && (
        <div className="flex flex-wrap items-center gap-2">
          <Select
            className="w-auto"
            aria-label={t("partsA.knowledgeOcr.readAgainWith")}
            value={chosen}
            disabled={busy}
            onChange={(e) => setChosen(e.target.value)}
          >
            <option value="">{t("partsA.knowledgeOcr.baseModel")}</option>
            {models.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </Select>
          <button
            type="button"
            className={buttonClasses("ghost", "sm")}
            disabled={busy || chosen === (override ?? "")}
            onClick={() => void readAgain()}
          >
            {t("partsA.knowledgeOcr.readAgain")}
          </button>
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

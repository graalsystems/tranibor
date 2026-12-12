// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { ErrorNote, Select, buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  SEARCH_LANGUAGES,
  languageLabel,
  type SearchLanguage,
} from "@/lib/knowledge";
import type { KnowledgeBase } from "@/lib/types";

/**
 * The search language of a built-in base: `simple` finds words as written, another also finds the forms
 * of a word in that language. Changing it re-tokenises the indexed passages in the background, said next to
 * the selector. Not offered for an external base, whose index decides.
 */
export function KnowledgeLanguage({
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
  const current: SearchLanguage = base.language ?? "simple";
  const [chosen, setChosen] = useState<SearchLanguage>(current);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [changed, setChanged] = useState(false);
  async function save() {
    setError(null);
    setBusy(true);
    try {
      await api.updateKnowledgeBase(org, base.slug, { language: chosen });
      setChanged(true);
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
    <div className="space-y-1" data-testid="knowledge-language">
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium text-ink-muted">
            {t("partsA.knowledgeIndex.language")}
          </span>
          <Select
            className="w-auto"
            aria-label={t("partsA.knowledgeIndex.language")}
            value={chosen}
            disabled={!canEdit || busy}
            onChange={(e) => {
              setChanged(false);
              setChosen(e.target.value as SearchLanguage);
            }}
          >
            {SEARCH_LANGUAGES.map((language) => (
              <option key={language} value={language}>
                {languageLabel(language)}
              </option>
            ))}
          </Select>
        </label>
        {canEdit && chosen !== current && (
          <button
            type="button"
            className={buttonClasses("secondary", "sm")}
            disabled={busy}
            onClick={() => void save()}
          >
            {t("partsA.knowledgeIndex.languageSave")}
          </button>
        )}
      </div>
      <p className="text-xs text-ink-muted">
        {t("partsA.knowledgeIndex.languageHelp")}
      </p>
      {changed && (
        <p role="status" className="text-xs">
          {t("partsA.knowledgeIndex.languageReindex")}
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

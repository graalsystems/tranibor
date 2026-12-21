// SPDX-License-Identifier: Apache-2.0
"use client";

import { ClassifyField, useClassName, useDefaultClass, useIsOrgAdmin } from "@/components/data-class-field";
import { Card } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { CLASS_LABEL } from "@/lib/library-model-words";
import type { KnowledgeBase } from "@/lib/types";

/**
 * The class of data a knowledge base holds (ADR 0351 §2). A restricted base is always secret (ADRs 0097 and 0114),
 * whatever is stored: the field is fixed and says so.
 */
export function KnowledgeDataClass({ org, base, onChange }: { org: string; base: KnowledgeBase; onChange: () => void }) {
  const { t } = useMessages();
  const name = useClassName();
  const canEdit = useIsOrgAdmin();
  const fallback = useDefaultClass();
  return (
    <Card title={t("partsB.dataClassField.label")}>
      {base.restricted ? (
        <div className="space-y-1 text-sm" data-testid="knowledge-data-class-fixed">
          <p className="font-medium">{t(CLASS_LABEL.secret)}</p>
          <p className="text-xs text-ink-muted">{t("partsB.dataClassField.restricted")}</p>
        </div>
      ) : (
        <ClassifyField
          label={t("partsB.dataClassField.label")}
          testId="knowledge-data-class"
          stored={base.data_class}
          unset={t("partsB.dataClassField.unset", { class: name(fallback) })}
          canEdit={canEdit}
          onSave={async (value) => {
            await api.updateKnowledgeBase(org, base.slug, { data_class: value });
            onChange();
          }}
        />
      )}
    </Card>
  );
}

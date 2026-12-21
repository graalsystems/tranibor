// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { Suspense } from "react";
import { ModelCataloguePanel } from "@/components/model-catalogue";
import { useMessages } from "@/lib/i18n";

/**
 * The organisation's model catalogue (S39-07, ADR 0060): which models its agents may use, for which
 * stage roles and usages, at which price, and which model backs each tier — whatever the gateway is.
 */
export default function ModelsPage() {
  const { t } = useMessages();
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-muted">
        {t("partsB.modelCatalogue.providersBefore")}{" "}
        <Link href="/admin/models/providers">
          {t("partsB.modelCatalogue.providersLink")}
        </Link>
        .
      </p>
      {/* The list keeps its filters in the address (S106-18): reading them needs a boundary. */}
      <Suspense fallback={null}>
        <ModelCataloguePanel />
      </Suspense>
    </div>
  );
}

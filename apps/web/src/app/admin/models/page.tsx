// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { ModelCataloguePanel } from "@/components/model-catalogue";

/**
 * The organisation's model catalogue (S39-07, ADR 0060): which models its agents may use, for which
 * stage roles and usages, at which price, and which model backs each tier — whatever the gateway is.
 */
export default function ModelsPage() {
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-muted">
        Which provider serves a model is set in <Link href="/admin/models/providers">Models › Providers</Link>.
      </p>
      <ModelCataloguePanel />
    </div>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { ModelRequestsPanel, ModelTabs } from "@/components/model-requests";

/** The requests members made for a model, answered by an administrator (S106-43, ADR 0384). */
export default function ModelRequestsPage() {
  return (
    <div className="space-y-4">
      <ModelTabs active="requests" />
      <ModelRequestsPanel />
    </div>
  );
}

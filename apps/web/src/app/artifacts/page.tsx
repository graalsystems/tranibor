// SPDX-License-Identifier: Apache-2.0
"use client";

import { OrgPageHeader } from "@/components/org-page-header";
import { KeptArtifacts } from "@/components/person-artifacts/kept-artifacts";
import { useMessages } from "@/lib/i18n";

/**
 * The signed-in person's artifacts (S95-04, ADR 0295 §6): those they kept, which outlive the discussions that
 * wrote them. What is shared with them joins this page as a second list (S95-07).
 */
export default function ArtifactsPage() {
  const { t } = useMessages();
  return (
    <div className="space-y-6">
      <OrgPageHeader title={t("shell.artifacts.title")} description={t("shell.artifacts.description")} />
      <KeptArtifacts />
    </div>
  );
}

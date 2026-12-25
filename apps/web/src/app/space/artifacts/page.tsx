// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { KeptArtifacts } from "@/components/person-artifacts/kept-artifacts";
import { OfferedTools } from "@/components/person-artifacts/offered-tools";
import { useMessages } from "@/lib/i18n";

/** The artifacts the person kept (ADR 0295 §6), the "Mine" of the Artifacts page; those shared with them stay there. */
export default function SpaceArtifactsPage() {
  const { t } = useMessages();
  return (
    <div className="space-y-6">
      <OfferedTools />
      <KeptArtifacts />
      <p className="text-sm text-ink-muted">
        <Link href="/artifacts?tab=shared">{t("shell.space.artifactsShared")}</Link>
      </p>
    </div>
  );
}

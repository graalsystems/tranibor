// SPDX-License-Identifier: Apache-2.0
"use client";

import { use } from "react";
import { ArtifactPage } from "@/components/person-artifacts/artifact-page";

/** One run of an artifact's recipe (S102-08): the artifact's page, that run open. Where its owner's notices lead. */
export default function ArtifactRunPage({ params }: { params: Promise<{ id: string; run: string }> }) {
  const { id, run } = use(params);
  return <ArtifactPage id={id} run={run} />;
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { use } from "react";
import { ArtifactPage } from "@/components/person-artifacts/artifact-page";

/** One artifact (S95-07): its owner's viewer, or the published version a reader is shown. */
export default function ArtifactByIdPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <ArtifactPage id={id} />;
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { use } from "react";
import { ModelDetail } from "@/components/library-model-detail";

/**
 * One model of the Library (S106-17). A catch-all, because a model's name holds slashes
 * (`openrouter/google/some-model:free`) and a proxy may rewrite an encoded one: the segments are the name.
 */
export default function LibraryModelPage({ params }: { params: Promise<{ name: string[] }> }) {
  const { name } = use(params);
  return <ModelDetail segments={name} />;
}

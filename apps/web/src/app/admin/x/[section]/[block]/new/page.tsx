// SPDX-License-Identifier: Apache-2.0
"use client";

import { use } from "react";
import { SectionCreatePage } from "@/components/admin/section-pages";

/** The creation page of a list an extension declares (OR-1204A, ADR 0265 §4). */
export default function SectionCreateRoute({
  params,
}: {
  params: Promise<{ section: string; block: string }>;
}) {
  const { section, block } = use(params);
  return <SectionCreatePage id={decodeURIComponent(section)} index={block} />;
}

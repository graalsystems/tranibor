// SPDX-License-Identifier: Apache-2.0
"use client";

import { use } from "react";
import { SectionRowPage } from "@/components/admin/section-pages";

/** A row of a list an extension declares (OR-1204A, ADR 0265 §5). */
export default function SectionRowRoute({
  params,
}: {
  params: Promise<{ section: string; block: string; key: string }>;
}) {
  const { section, block, key } = use(params);
  return (
    <SectionRowPage
      id={decodeURIComponent(section)}
      index={block}
      rowKey={decodeURIComponent(key)}
    />
  );
}

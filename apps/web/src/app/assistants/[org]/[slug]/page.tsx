// SPDX-License-Identifier: Apache-2.0
"use client";

import { use } from "react";
import { AssistantWorkspace } from "@/components/assistants/assistant-workspace";

/** One assistant, for me: memory, connected accounts, tasks, inbox, sources (S63-18); `?tab=` opens one. */
export default function AssistantPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; slug: string }>;
  searchParams: Promise<{ tab?: string | string[] }>;
}) {
  const { org, slug } = use(params);
  const { tab } = use(searchParams);
  return <AssistantWorkspace org={org} slug={slug} initialTab={typeof tab === "string" ? tab : undefined} />;
}

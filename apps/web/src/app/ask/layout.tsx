// SPDX-License-Identifier: Apache-2.0
"use client";

import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import { DiscussionSidebar } from "@/components/ask/discussion-sidebar";

/**
 * Ask: the person's discussions on the left, the open one on the right (S63-55). On a small screen an open
 * discussion takes the whole width; its head links back to the list (S63-91).
 */
export default function AskLayout({ children }: { children: ReactNode }) {
  const params = useParams<{ id?: string }>();
  const selected = params?.id ? decodeURIComponent(params.id) : undefined;
  return (
    <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
      <aside className={selected ? "hidden min-w-0 lg:block" : "min-w-0"}>
        <DiscussionSidebar selected={selected} />
      </aside>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

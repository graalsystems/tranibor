// SPDX-License-Identifier: Apache-2.0
"use client";

import { DiscussionSidebar } from "@/components/ask/discussion-sidebar";
import { Card } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/** The person's discussions (Ask's list, ADR 0236): searched, filtered and opened from here as from Ask. */
export default function SpaceDiscussionsPage() {
  const { t } = useMessages();
  return (
    <Card title={t("shell.space.discussionsTitle")}>
      <div className="h-[60vh] min-h-80">
        <DiscussionSidebar />
      </div>
    </Card>
  );
}

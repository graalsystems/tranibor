// SPDX-License-Identifier: Apache-2.0
"use client";

import { EventRules } from "@/components/event-rules/event-rules";
import { OrgPageHeader } from "@/components/org-page-header";
import { useMessages } from "@/lib/i18n";

/** My event rules and the proposals they filed (S89-71, ADR 0273 §9-§11). */
export default function EventRulesPage() {
  const { t } = useMessages();
  return (
    <div className="space-y-6">
      <OrgPageHeader title={t("shell.eventRules.title")} eyebrow={t("shell.nav.assistants")} />
      <EventRules />
    </div>
  );
}

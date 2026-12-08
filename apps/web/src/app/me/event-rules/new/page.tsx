// SPDX-License-Identifier: Apache-2.0
"use client";

import { NewEventRule } from "@/components/event-rules/event-rules";
import { OrgPageHeader } from "@/components/org-page-header";
import { useMessages } from "@/lib/i18n";

/** Write an event rule: the creation page of my event rules (ADR 0265 §4). */
export default function NewEventRulePage() {
  const { t } = useMessages();
  return (
    <div className="space-y-6">
      <OrgPageHeader title={t("shell.eventRules.add")} eyebrow={t("shell.eventRules.title")} />
      <NewEventRule />
    </div>
  );
}

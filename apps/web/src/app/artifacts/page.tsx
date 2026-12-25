// SPDX-License-Identifier: Apache-2.0
"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { OrgPageHeader } from "@/components/org-page-header";
import { AutomationsList } from "@/components/person-artifacts/automations-list";
import { KeptArtifacts } from "@/components/person-artifacts/kept-artifacts";
import { OfferedTools } from "@/components/person-artifacts/offered-tools";
import { SharedWithMe } from "@/components/person-artifacts/shared-with-me";
import { tabClasses } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

const TABS = ["mine", "shared", "automations"] as const;
type Tab = (typeof TABS)[number];

/**
 * The signed-in person's artifacts (S95-04 and S95-07, ADR 0295 §6 and §9), in three lists: those they kept, which
 * outlive the discussions that wrote them, those others shared with them, and those they scheduled (S108-04, ADR
 * 0356 §5). `?tab=shared` opens the second, `?tab=automations` the third.
 */
export default function ArtifactsPage() {
  const { t } = useMessages();
  const asked = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab>(TABS.find((each) => each === asked) ?? "mine");
  function show(next: Tab) {
    setTab(next);
    // The address follows the tab, so that it can be given to someone; nothing is loaded again for it.
    window.history.replaceState(null, "", next === "mine" ? "/artifacts" : `/artifacts?tab=${next}`);
  }
  return (
    <div className="space-y-6">
      <OrgPageHeader title={t("shell.artifacts.title")} description={t("shell.artifacts.description")} />
      <div role="tablist" aria-label={t("shell.artifacts.tabs")} className="flex gap-6 border-b border-line">
        {TABS.map((each) => (
          <button key={each} type="button" role="tab" id={`artifacts-tab-${each}`} aria-selected={tab === each} aria-controls="artifacts-list" className={tabClasses(tab === each)} onClick={() => show(each)}>
            {t(`shell.artifacts.tab.${each}`)}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="artifacts-list" aria-labelledby={`artifacts-tab-${tab}`}>
        {tab === "mine" ? (
          <div className="space-y-6">
            <OfferedTools />
            <KeptArtifacts />
          </div>
        ) : tab === "shared" ? (
          <SharedWithMe />
        ) : (
          <AutomationsList />
        )}
      </div>
    </div>
  );
}

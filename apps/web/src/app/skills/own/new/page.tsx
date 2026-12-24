// SPDX-License-Identifier: Apache-2.0
"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { OrgPageHeader } from "@/components/org-page-header";
import { SkillEditor } from "@/components/skills/skill-editor";
import { Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/** A new skill, on a page of its own (rule A, ADR 0265): the person's, or with `?project=` that project's. */
function NewOwnSkill() {
  const { t } = useMessages();
  const project = useSearchParams().get("project");
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("agents.own.new")}
        eyebrow={project ? t("agents.own.forProject", { project }) : t("agents.own.forMe")}
        description={t("agents.own.intro")}
      />
      <SkillEditor owner={project ? { scope: "project", project } : { scope: "personal" }} />
    </div>
  );
}

export default function NewOwnSkillPage() {
  const { t } = useMessages();
  return (
    <Suspense fallback={<Empty>{t("agents.own.reading")}</Empty>}>
      <NewOwnSkill />
    </Suspense>
  );
}

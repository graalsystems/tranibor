// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { use } from "react";
import { OrgPageHeader } from "@/components/org-page-header";
import { SkillEditor } from "@/components/skills/skill-editor";
import { Empty, ErrorNote } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { getScopedSkill, getScopedSkillVersion } from "@/lib/scoped-skills-api";
import { useSession } from "@/lib/session";

/** The next version of a skill, starting from the latest one. */
export default function NewVersionPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { t } = useMessages();
  const { org } = useSession();
  const skill = useQuery({ queryKey: ["own-skill", org, id], queryFn: () => getScopedSkill(org, id), enabled: !!org });
  const latest = skill.data?.latest_version;
  const version = useQuery({
    queryKey: ["own-skill-version", org, id, latest],
    queryFn: () => getScopedSkillVersion(org, id, latest ?? 1),
    enabled: latest !== undefined,
  });
  // The editor, once shown, stays: a read that fails later does not take away what is being typed.
  if (!skill.data || !version.data) {
    const error = skill.error ?? version.error;
    return error ? <ErrorNote>{String(error)}</ErrorNote> : <Empty>{t("agents.own.reading")}</Empty>;
  }
  if (!skill.data.may_edit) return <ErrorNote>{t("agents.own.readOnly")}</ErrorNote>;
  return (
    <div className="space-y-6">
      <OrgPageHeader title={t("agents.own.versionOf", { name: skill.data.name })} description={t("agents.own.intro")} />
      <SkillEditor
        owner={{ scope: skill.data.scope, project: skill.data.project }}
        skill={skill.data}
        files={version.data.files ?? {}}
      />
    </div>
  );
}

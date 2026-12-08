// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { GitImport } from "@/components/skills/gate";
import { Card, ErrorNote, buttonClasses } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { skillHref } from "@/lib/skill-slug";

/**
 * Import a skill (rule A, ADR 0265): the forms that sat under the installed skills, on a page of their
 * own. From a repository, the preview resolves the reference to a commit and the import pins it; from a
 * zip, the skill's next version (or its first) is published and its page opens.
 */
export default function NewSkillPage() {
  const { t } = useMessages();
  const { org } = useSession();
  const client = useQueryClient();
  const router = useRouter();
  const fileInput = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  async function importArchive(archive: File) {
    setError(null);
    setDone(null);
    try {
      const skill = await api.importSkill(org, archive);
      await client.invalidateQueries({ queryKey: ["skills", org] });
      if (skill.review_status === "pending_review") {
        // A high-risk version waits for a second administrator: say so before anything else.
        setDone(
          t("agents.skills.published", {
            slug: skill.slug,
            version: skill.latest_version,
          }) + t("agents.skills.highRisk"),
        );
      } else {
        router.push(skillHref(skill.slug));
      }
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("agents.skills.importRefused"),
      );
    } finally {
      if (fileInput.current) fileInput.current.value = "";
    }
  }
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("agents.skills.import")}
        eyebrow={t("agents.composition.skills")}
        description={t("agents.skills.importDescription")}
        actions={
          <Link href="/skills" className={buttonClasses("secondary")}>
            {t("agents.skills.allSkills")}
          </Link>
        }
      />
      <Card title={t("agents.skills.importRepo")}>
        <GitImport
          org={org}
          onImported={() =>
            void client.invalidateQueries({ queryKey: ["skills", org] })
          }
        />
      </Card>
      <Card title={t("agents.skills.import")}>
        <div className="space-y-2 text-sm">
          <p className="text-ink-muted">{t("agents.skills.importHint")}</p>
          <label className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-ink-muted">
              {t("agents.skills.archive")}
            </span>
            <input
              className="min-w-0 max-w-full"
              ref={fileInput}
              type="file"
              accept=".zip,application/zip"
              onChange={(event) => {
                const archive = event.target.files?.[0];
                if (archive) void importArchive(archive);
              }}
            />
          </label>
          {done && <p role="status">{done}</p>}
          {error && <ErrorNote>{error}</ErrorNote>}
        </div>
      </Card>
    </div>
  );
}

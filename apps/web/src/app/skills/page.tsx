// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useRef, useState } from "react";
import { Glossary } from "@/components/glossary";
import { GitImport, RiskBadge } from "@/components/skills/gate";
import { SkillView } from "@/components/skills/skill-view";
import { SkillTabs } from "@/components/skills/tabs";
import { Button, Card, Empty, ErrorNote } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { RESERVED_SKILL_SLUGS, skillHref } from "@/lib/skill-slug";

/**
 * The organisation's skill library (ADR 0033): a folder whose `SKILL.md` says when
 * to use it, imported as a zip, versioned, never rewritten. A skill declares no permission:
 * what the agent can do is said by its version, and the runner checks each skill's fingerprint.
 */
export default function SkillsPage() {
  const { t } = useMessages();
  return (
    <Suspense fallback={<Empty>{t("agents.skills.reading")}</Empty>}>
      <SkillsOrOne />
    </Suspense>
  );
}

/**
 * `?skill=<slug>` shows that skill in place of the list (S55-18): the way to open a skill published
 * under a slug a console page took before S55-17, whose own page is that console page.
 */
function SkillsOrOne() {
  const shown = useSearchParams().get("skill");
  return shown ? <SkillView slug={shown} /> : <Skills />;
}

function Skills() {
  const { t } = useMessages();
  const { org } = useSession();
  const client = useQueryClient();
  // One page at a time (ADR 0206): "More" asks for the next by its cursor, nothing is cut in the browser.
  const skills = useInfiniteQuery({
    queryKey: ["skills", org, "pages"],
    queryFn: ({ pageParam }) =>
      api.skillsPage(org, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const rows = skills.data?.pages.flatMap((page) => page.items) ?? [];
  const fileInput = useRef<HTMLInputElement>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [fait, setFait] = useState<string | null>(null);
  async function importer(archive: File) {
    setErreur(null);
    try {
      const skill = await api.importSkill(org, archive);
      setFait(
        t("agents.skills.published", {
          slug: skill.slug,
          version: skill.latest_version,
        }) +
          (skill.review_status === "pending_review"
            ? t("agents.skills.highRisk")
            : ""),
      );
      await client.invalidateQueries({ queryKey: ["skills", org] });
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("agents.skills.importRefused"),
      );
    } finally {
      if (fileInput.current) fileInput.current.value = "";
    }
  }
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <OrgPageHeader
          title={t("agents.composition.skills")}
          eyebrow={t("agents.skills.eyebrow")}
          description={
            <>
              {t("agents.skills.descA")} <code>SKILL.md</code>{" "}
              {t("agents.skills.descB")} <code>allowed-tools</code>{" "}
              {t("agents.skills.descC")}
            </>
          }
        />
        <Glossary ici="skills" />
        <SkillTabs active="installed" />
      </div>
      <Card title={t("agents.skillTabs.installed")}>
        {skills.error ? (
          <ErrorNote>{String(skills.error)}</ErrorNote>
        ) : !skills.data ? (
          <p className="text-sm text-ink-muted">
            {t("agents.skills.readingInstalled")}
          </p>
        ) : rows.length === 0 ? (
          <Empty
            title={t("agents.skills.none")}
            action={
              <Link href="/skills/library" className="text-sm underline">
                {t("agents.skills.browse")}
              </Link>
            }
          >
            {t("agents.skills.noneBody")}
          </Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="installed-skills">
              <thead className="text-left text-xs text-ink-muted">
                <tr>
                  <th className="py-1 font-normal">
                    {t("agents.remote.skill")}
                  </th>
                  <th className="py-1 font-normal">
                    {t("agents.definition.version")}
                  </th>
                  <th className="py-1 font-normal">
                    {t("agents.skills.gate")}
                  </th>
                  <th className="py-1 font-normal">
                    {t("agents.skills.usedBy")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((skill) => (
                  <tr key={skill.slug} className="border-t border-line">
                    <td className="py-2">
                      <Link
                        href={skillHref(skill.slug)}
                        className="font-medium hover:underline"
                      >
                        {skill.slug}
                      </Link>
                      {skill.description && (
                        <p className="text-xs text-ink-muted">
                          {skill.description}
                        </p>
                      )}
                      {RESERVED_SKILL_SLUGS.includes(skill.slug) && (
                        <p
                          className="text-xs text-ink-muted"
                          data-testid={`skill-hidden-${skill.slug}`}
                        >
                          {t("agents.skills.reserved")}
                        </p>
                      )}
                    </td>
                    <td>v{skill.latest_version}</td>
                    <td>
                      <RiskBadge
                        risk={skill.risk}
                        reviewStatus={skill.review_status}
                      />
                    </td>
                    <td className="text-xs">
                      {(skill.used_by ?? []).length === 0
                        ? "—"
                        : (skill.used_by ?? []).map((agent) => (
                            <Link
                              key={agent}
                              href={`/agents/${agent.split("@")[0]}`}
                              className="mr-2 underline"
                            >
                              {agent}
                            </Link>
                          ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {skills.hasNextPage && (
          <div className="mt-3">
            <Button
              size="sm"
              onClick={() => void skills.fetchNextPage()}
              disabled={skills.isFetchingNextPage}
            >
              {t("agents.common.more")}
            </Button>
          </div>
        )}
      </Card>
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
                if (archive) void importer(archive);
              }}
            />
          </label>
          {fait && <p role="status">{fait}</p>}
          {erreur && <ErrorNote>{erreur}</ErrorNote>}
        </div>
      </Card>
    </div>
  );
}

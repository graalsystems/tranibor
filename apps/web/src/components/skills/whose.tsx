// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { DataTable, type DataColumn } from "@/components/data-table";
import { OrgPageHeader } from "@/components/org-page-header";
import { ProjectPicker } from "@/components/pickers/directory";
import { ShareRequests } from "@/components/skills/share-requests";
import { ownListHref, ownSkillHref } from "@/components/skills/skill-editor";
import { SkillTabs } from "@/components/skills/tabs";
import { Badge, ErrorNote, Tabs, tabClasses } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { canWriteProjectSkills } from "@/lib/memberships";
import { nextCursor, useEveryPage } from "@/lib/paging";
import { getAskSkillSettings, listScopedSkills } from "@/lib/scoped-skills-api";
import { useSession } from "@/lib/session";
import type { ScopedSkill } from "@tranibor/contracts/api";

export type Whose = "org" | "mine" | "project";

/** Whose skills the list shows: the organisation's (the default), the person's, or a project's. */
export function WhoseTabs({ active }: { active: Whose }) {
  const { t } = useMessages();
  const tabs = [
    ["org", "/skills", "agents.own.org"],
    ["mine", "/skills?scope=mine", "agents.own.mine"],
    ["project", "/skills?scope=project", "agents.own.projects"],
  ] as const;
  return (
    <Tabs aria-label={t("agents.own.whose")}>
      {tabs.map(([key, href, label]) => (
        <Link key={key} href={href} className={tabClasses(active === key)} aria-current={active === key ? "page" : undefined}>
          {t(label)}
        </Link>
      ))}
    </Tabs>
  );
}

/** The person's skills, or one project's, as the console's table (rule A, ADR 0265). */
export function OwnSkills({ whose, project }: { whose: "mine" | "project"; project: string }) {
  const { t } = useMessages();
  const { org, me } = useSession();
  const router = useRouter();
  const owner = whose === "mine" ? { scope: "personal" as const } : { scope: "project" as const, project };
  const chosen = whose === "mine" || !!project;
  const skills = useInfiniteQuery({
    queryKey: ["own-skills", org, owner.scope, whose === "project" ? project : ""],
    // The active ones, then the archived ones: this page is where one is brought back.
    queryFn: ({ pageParam }) => listScopedSkills(org, owner, pageParam.archived, pageParam.cursor),
    initialPageParam: { archived: false } as { archived: boolean; cursor?: string },
    getNextPageParam: (last, _pages, { archived }) => {
      const cursor = nextCursor(last);
      return cursor ? { archived, cursor } : archived ? undefined : { archived: true };
    },
    enabled: !!org && chosen,
  });
  useEveryPage(skills);
  const settings = useQuery({
    queryKey: ["ask-skills", org],
    queryFn: () => getAskSkillSettings(org),
    enabled: !!org,
  });
  const off = settings.data?.own_skills === false;
  const mayWrite = whose === "mine" || canWriteProjectSkills(me?.memberships ?? [], org, project);
  const rows = skills.data?.pages.flatMap((page) => page.items) ?? [];
  const columns: DataColumn<ScopedSkill>[] = [
    {
      key: "name",
      header: t("agents.own.skill"),
      cell: (skill) => (
        <span className="flex flex-col">
          <span data-verbatim>{skill.name}</span>
          {skill.description && (
            <span className="text-xs font-normal text-ink-muted" data-verbatim>
              {skill.description}
            </span>
          )}
        </span>
      ),
      sortValue: (skill) => skill.name,
    },
    {
      key: "version",
      header: t("agents.definition.version"),
      cell: (skill) => <span className="font-mono">v{skill.latest_version}</span>,
      sortValue: (skill) => skill.latest_version,
    },
    {
      key: "state",
      header: t("agents.own.state"),
      cell: (skill) => (
        <Badge tone={skill.status === "active" ? "ok" : "neutral"} dot={false}>
          {t(skill.status === "active" ? "agents.own.active" : "agents.own.archived")}
        </Badge>
      ),
      sortValue: (skill) => skill.status,
    },
  ];
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <OrgPageHeader title={t("agents.composition.skills")} description={t("agents.own.intro")} />
        <SkillTabs active="installed" />
        <WhoseTabs active={whose} />
      </div>
      <ShareRequests />
      {whose === "project" && (
        <label className="block space-y-1 text-xs text-ink-muted">
          <span>{t("agents.own.project")}</span>
          <ProjectPicker
            org={org}
            aria-label={t("agents.own.project")}
            className="w-64 max-w-full"
            value={project}
            onChange={(slug) => router.replace(slug ? ownListHref({ scope: "project", project: slug }) : "/skills?scope=project")}
          />
        </label>
      )}
      {off && <p className="text-sm text-ink-muted">{t("agents.own.off")}</p>}
      {chosen && !mayWrite && <p className="text-sm text-ink-muted">{t("agents.own.ownerOnly")}</p>}
      {!chosen ? (
        <p className="text-sm text-ink-muted">{t("agents.own.chooseProject")}</p>
      ) : skills.error ? (
        <ErrorNote>{String(skills.error)}</ErrorNote>
      ) : !skills.data ? (
        <p className="text-sm text-ink-muted">{t("agents.own.reading")}</p>
      ) : (
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(skill) => skill.id}
          searchText={(skill) => `${skill.name} ${skill.description ?? ""}`}
          searchPlaceholder={t("agents.own.search")}
          rowHref={(skill) => ownSkillHref(skill.id)}
          createHref={
            mayWrite && !off
              ? whose === "mine"
                ? "/skills/own/new"
                : `/skills/own/new?project=${encodeURIComponent(project)}`
              : undefined
          }
          createLabel={t("agents.own.new")}
          caption={t("agents.composition.skills")}
          testId="own-skills"
          rowTestId={(skill) => `own-skill-${skill.name}`}
          initialSort={{ key: "name", direction: "asc" }}
          empty={t(whose === "mine" ? "agents.own.noneMine" : "agents.own.noneProject")}
        />
      )}
    </div>
  );
}

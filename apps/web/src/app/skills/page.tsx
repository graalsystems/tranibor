// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import { Glossary } from "@/components/glossary";
import { RiskBadge } from "@/components/skills/gate";
import { SkillView } from "@/components/skills/skill-view";
import { ShareRequests } from "@/components/skills/share-requests";
import { SkillTabs } from "@/components/skills/tabs";
import { OwnSkills, WhoseTabs } from "@/components/skills/whose";
import { Badge, Empty, ErrorNote } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { nextCursor, useEveryPage } from "@/lib/paging";
import { useSession } from "@/lib/session";
import { RESERVED_SKILL_SLUGS, skillHref } from "@/lib/skill-slug";
import type { Skill } from "@/lib/types";

/** Where a skill is imported, from a repository or a zip: a page of its own (rule A, ADR 0265). */
const NEW_SKILL_HREF = "/skills/new";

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
 * `?scope=mine` and `?scope=project&project=<slug>` list the person's and a project's skills (ADR 0362);
 * without either, the organisation's, as before.
 */
function SkillsOrOne() {
  const params = useSearchParams();
  const shown = params.get("skill");
  if (shown) return <SkillView slug={shown} />;
  const scope = params.get("scope");
  if (scope === "mine" || scope === "project")
    return <OwnSkills whose={scope} project={params.get("project") ?? ""} />;
  return <Skills />;
}

/**
 * The installed skills as the console's table (rule A, ADR 0265): search, sortable columns, pages, a row
 * opening the skill, and Import opening `/skills/new`. Every page of the API is read first (ADR 0265 §6).
 * A skill has no gesture that applies to several at once (its versions are approved one by one, on its
 * page), so the rows carry no tick.
 */
function Skills() {
  const { t } = useMessages();
  const { org } = useSession();
  const skills = useInfiniteQuery({
    queryKey: ["skills", org, "pages"],
    queryFn: ({ pageParam }) =>
      api.skillsPage(org, { cursor: pageParam, limit: 100 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  useEveryPage(skills);
  const rows = skills.data?.pages.flatMap((page) => page.items) ?? [];
  const columns: DataColumn<Skill>[] = [
    {
      key: "slug",
      header: t("agents.remote.skill"),
      cell: (skill) => (
        <span className="flex flex-col">
          <span className="flex flex-wrap items-center gap-2">
            <span data-verbatim>{skill.slug}</span>
            {skill.status === "archived" && (
              <Badge tone="neutral" dot={false}>
                {t("agents.own.archived")}
              </Badge>
            )}
          </span>
          {skill.description && (
            <span className="text-xs font-normal text-ink-muted" data-verbatim>
              {skill.description}
            </span>
          )}
          {RESERVED_SKILL_SLUGS.includes(skill.slug) && (
            <span
              className="text-xs font-normal text-ink-muted"
              data-testid={`skill-hidden-${skill.slug}`}
            >
              {t("agents.skills.reserved")}
            </span>
          )}
        </span>
      ),
      sortValue: (skill) => skill.slug,
    },
    {
      key: "version",
      header: t("agents.definition.version"),
      cell: (skill) => <span className="font-mono">v{skill.latest_version}</span>,
      sortValue: (skill) => skill.latest_version,
    },
    {
      key: "gate",
      header: t("agents.skills.gate"),
      cell: (skill) => (
        <RiskBadge risk={skill.risk} reviewStatus={skill.review_status} />
      ),
      sortValue: (skill) =>
        `${skill.review_status ?? "approved"} ${skill.risk ?? ""}`,
    },
    {
      key: "usedBy",
      header: t("agents.skills.usedBy"),
      className: "text-xs",
      cell: (skill) =>
        (skill.used_by ?? []).length === 0 ? (
          <span className="text-ink-muted">{t("agents.skills.noAgent")}</span>
        ) : (
          <span className="flex flex-wrap gap-x-2">
            {(skill.used_by ?? []).map((agent) => (
              <Link
                key={agent}
                href={`/agents/${agent.split("@")[0]}`}
                className="underline"
              >
                {agent}
              </Link>
            ))}
          </span>
        ),
      sortValue: (skill) => (skill.used_by ?? []).length,
    },
  ];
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
        <WhoseTabs active="org" />
      </div>
      <ShareRequests />
      {skills.error ? (
        <ErrorNote>{String(skills.error)}</ErrorNote>
      ) : !skills.data ? (
        <p className="text-sm text-ink-muted">
          {t("agents.skills.readingInstalled")}
        </p>
      ) : (
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(skill) => skill.slug}
          searchText={(skill) =>
            [skill.slug, skill.description ?? "", ...(skill.used_by ?? [])].join(
              " ",
            )
          }
          searchPlaceholder={t("agents.skills.search")}
          rowHref={(skill) => skillHref(skill.slug)}
          createHref={NEW_SKILL_HREF}
          createLabel={t("agents.skills.import")}
          caption={t("agents.skillTabs.installed")}
          testId="installed-skills"
          rowTestId={(skill) => `skill-${skill.slug}`}
          initialSort={{ key: "slug", direction: "asc" }}
          empty={
            <>
              <strong className="block">{t("agents.skills.none")}</strong>
              {t("agents.skills.noneBody")}{" "}
              <Link href="/skills/library" className="underline">
                {t("agents.skills.browse")}
              </Link>
            </>
          }
        />
      )}
    </div>
  );
}

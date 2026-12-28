// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRecordVisit } from "@/lib/use-recents";
import { redirect, usePathname } from "next/navigation";
import { use, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { projectSection, projectTrail } from "@/components/shell/navigation";
import { ConfidentialName } from "@/components/project/confidential-badge";
import { PageHeader } from "@/components/page-header";
import {
  BreadcrumbBase,
  Breadcrumbs,
  type BreadcrumbStep,
} from "@/components/ui";
import { api, qualify } from "@/lib/api";
import { keyNames, useLiveRefresh } from "@/lib/live";
import { useMessages } from "@/lib/i18n";
import { isSpaceSlug, SPACE_PATH, spaceRedirect } from "@/lib/spaces";

export default function ProjectLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const pathname = usePathname();
  const { t } = useMessages();
  // A member's space is never a project (ADR 0348 §5): its frame is My space, and only its work items, runs and
  // actions keep their address here. It has no project to read.
  const space = isSpaceSlug(slug);
  const leadsToMySpace = spaceRedirect(slug, pathname ?? "");
  // The title is the project's NAME ("Billing API"), as on its card in the list (S23-04). Same key
  // as the overview and the sidebar: a single read.
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
    enabled: !space,
  });
  // Live (S59-08): what happens in the project refetches its board, inbox and overview.
  useLiveRefresh(`/projects/${qualify(slug)}/events/stream`, keyNames(slug));
  const name = project.data?.name ?? slug;
  useRecordVisit("project", `/p/${slug}`, project.data?.name);
  // No tab row any more (S30-03): the sidebar lists the project's sections, the trail says where one is.
  const base: BreadcrumbStep[] = space
    ? [{ href: SPACE_PATH, label: t("shell.space.title") }]
    : [
        { href: "/projects", label: t("project.layout.projects") },
        { href: `/p/${slug}`, label: <span data-verbatim>{name}</span> },
      ];
  if (leadsToMySpace) redirect(leadsToMySpace);
  const trail = projectTrail(slug, pathname, t);
  // The header names the section one is in, in its family's colour, under the project's name (S55-02):
  // "FON · Board", not "FON" over every page. The overview is the project itself.
  const section = projectSection(slug, pathname, t);
  const overview =
    !section || section.entry.href === `/p/${encodeURIComponent(slug)}`;
  const heading = (
    <ConfidentialName
      name={name}
      confidential={project.data?.confidential === true}
    />
  );
  return (
    <BreadcrumbBase.Provider value={base}>
      <div className="space-y-6">
        {trail && <Breadcrumbs steps={trail} />}
        {/* A ticket and a run write their own trail and title (their key, their name): no section header
            above them (S55-05). */}
        {trail && (
          <PageHeader
            icon={section?.entry.icon}
            hue={section?.hue}
            eyebrow={overview ? undefined : heading}
            title={overview ? heading : section.entry.label}
          />
        )}
        {children}
      </div>
    </BreadcrumbBase.Provider>
  );
}

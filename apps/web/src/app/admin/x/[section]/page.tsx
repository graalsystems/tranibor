// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRouter } from "next/navigation";
import { use, useEffect } from "react";
import { SectionRendue } from "@/components/admin/section";
import { isIdentitySection } from "@/components/shell/navigation";
import { Empty, ErrorNote } from "@/components/ui";
import { useAdminSections } from "@/lib/admin-sections";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** A section declared by an extension, rendered by the console (ADR 0032). */
export default function SectionPage({
  params,
}: {
  params: Promise<{ section: string }>;
}) {
  const { section: id } = use(params);
  const { org } = useSession();
  const { t } = useMessages();
  const sections = useAdminSections(org);
  const router = useRouter();
  const section = sections.data?.find((candidate) => candidate.id === id);
  // An identity section lives on the Identity page (S44-04): an old link lands there.
  const folded = !!section && isIdentitySection(section);
  // A section that completes a page of the core is drawn there (S95-18).
  const completed = section?.page;
  useEffect(() => {
    if (folded) router.replace(`/admin/identity#${id}`);
    else if (completed) router.replace(`/admin/${completed}`);
  }, [completed, folded, id, router]);
  if (sections.error) return <ErrorNote>{String(sections.error)}</ErrorNote>;
  if (!sections.data) return <Empty>{t("admin.section.reading")}</Empty>;
  if (!section)
    return (
      <Empty title={t("admin.section.noSuchTitle")}>
        {t("admin.section.noSuch")}
      </Empty>
    );
  if (folded) return <Empty>{t("admin.section.openingIdentity")}</Empty>;
  if (completed) return <Empty>{t("admin.section.reading")}</Empty>;
  return <SectionRendue section={section} org={org} />;
}

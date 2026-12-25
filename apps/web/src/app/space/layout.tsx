// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ReactNode } from "react";
import { OrgPageHeader } from "@/components/org-page-header";
import { FrozenBanner, MonthAgainstCap, SpaceTabs, useMySpace } from "@/components/space/my-space";
import { ReadState } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * My space (ADR 0348 §1): the place of what the person does on their own behalf in this organisation — their
 * discussions, what runs in their name, its runs and their outputs, their files and memory, the accounts they lent,
 * and what it all costs against the organisation's cap. Never a project: no members, settings or danger zone. Each
 * tab is a page; the header holds the month against the cap, and a frozen space says it reads only.
 */
export default function SpaceLayout({ children }: { children: ReactNode }) {
  const { t } = useMessages();
  const { org } = useSession();
  const space = useMySpace(org);
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("shell.space.title")}
        eyebrow={<span data-verbatim>{org}</span>}
        description={t("shell.space.description")}
        actions={space.data?.month ? <MonthAgainstCap month={space.data.month} /> : undefined}
      />
      <ReadState lecture={space} quoi={t("shell.space.reading")} />
      <FrozenBanner space={space.data} />
      <SpaceTabs />
      {children}
    </div>
  );
}

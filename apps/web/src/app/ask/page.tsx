// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { OrgPageHeader } from "@/components/org-page-header";
import { buttonClasses } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/** Ask with no discussion open: the list is on the left, an assistant starts a new one. */
export default function AskPage() {
  const { t } = useMessages();
  return (
    <div className="space-y-4">
      <OrgPageHeader
        title={t("ask.title")}
        eyebrow={t("ask.discussions")}
        description={t("ask.pickDiscussion")}
        actions={
          <Link href="/assistants" className={buttonClasses("secondary")}>
            {t("ask.assistants")}
          </Link>
        }
      />
    </div>
  );
}

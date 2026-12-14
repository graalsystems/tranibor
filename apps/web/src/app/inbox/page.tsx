// SPDX-License-Identifier: Apache-2.0
"use client";

import { ProjectPicker } from "@/components/pickers/directory";
import { useRouter, useSearchParams } from "next/navigation";
import { InboxView } from "@/components/inbox-view";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** The organisation's inbox (S23-02), narrowable to one project with `?project=` (S39-04). */
export default function InboxPage() {
  const { org } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const project = useSearchParams().get("project") ?? undefined;
  const picker = (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-ink-muted">{t("shell.inboxPage.project")}</span>
      <ProjectPicker
        org={org}
        aria-label={t("shell.inboxPage.project")}
        emptyLabel={t("shell.inboxPage.allProjects")}
        className="w-64"
        value={project ?? ""}
        onChange={(slug) =>
          router.replace(
            slug ? `/inbox?project=${encodeURIComponent(slug)}` : "/inbox",
          )
        }
      />
    </label>
  );
  return (
    <InboxView
      key={project ?? "all"}
      project={project}
      projectControl={picker}
    />
  );
}

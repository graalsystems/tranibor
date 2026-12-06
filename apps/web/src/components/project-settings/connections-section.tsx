// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { Connectors } from "@/components/connectors";
import { ReceivedEvents } from "@/components/project-settings/received-events";
import { SettingsSection } from "@/components/project-settings/section";
import { Triggers } from "@/components/project-settings/triggers";
import { rich } from "@/components/project/rich";
import { useMessages } from "@/lib/i18n";

/** What the project is connected to: a card per system, an icon, a state a person can read. */
export function ConnectionsSection({ slug }: { slug: string }) {
  const { t } = useMessages();
  return (
    <SettingsSection
      id="connections"
      title={t("project.connections.title")}
      lead={rich(t("project.connections.lead"), {
        admin: (
          <Link href="/connectors/installed" className="underline">
            {t("project.connections.adminLink")}
          </Link>
        ),
        types: (
          <Link
            href={`/connectors/types?project=${encodeURIComponent(slug)}`}
            className="underline"
          >
            {t("project.connections.typesLink")}
          </Link>
        ),
      })}
    >
      <Connectors slug={slug} />
      <div className="mt-4">
        <Triggers slug={slug} />
      </div>
      <div className="mt-4">
        <ReceivedEvents slug={slug} />
      </div>
    </SettingsSection>
  );
}

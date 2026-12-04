// SPDX-License-Identifier: Apache-2.0
"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, use } from "react";
import { InstalledConnectorView } from "@/components/connectors/installed-connector";
import { Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * One installed connector (OR-1204-22): what it is for, its version, address and sign-in, which projects
 * reach it, its settings and every tool. `?discovery=` says what the catalogue's first discovery found;
 * `?settings=open` brings its settings into view (a plugin's server to configure).
 */
export default function InstalledConnectorPage({
  params,
}: {
  params: Promise<{ name: string }>;
}) {
  const { name } = use(params);
  return (
    <Suspense>
      <Connector name={decodeURIComponent(name)} />
    </Suspense>
  );
}

function Connector({ name }: { name: string }) {
  const { org } = useSession();
  const { t } = useMessages();
  const query = useSearchParams();
  if (!org) return <Empty>{t("admin.common.readingSession")}</Empty>;
  return (
    <InstalledConnectorView
      key={name}
      org={org}
      name={name}
      discovery={query.get("discovery")}
      openSettings={query.get("settings") === "open"}
    />
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

/** What a customer's installation lacks, by the contract's code: each said in the console's words, with its gesture. */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import type { AppInstallation, AppMissing } from "@tranibor/contracts/api";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Button, ErrorNote, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { installedConnectorHref } from "@/lib/installed-connectors";
import { customerHref, projectHref, ProjectAccess, said } from "./common";

interface Gestures {
  org: string;
  installation: AppInstallation;
  onChanged: () => void;
  /** On the customer's own page: open its forms. Elsewhere the gesture leads to that page. */
  onInvite?: (role?: string) => void;
  onSettings?: () => void;
}

export function MissingList(props: Gestures) {
  const { t } = useMessages();
  if (props.installation.missing.length === 0)
    return <p className="text-sm">{t("appsAdmin.customer.nothingMissing")}</p>;
  return (
    <ul className="space-y-3 text-sm">
      {props.installation.missing.map((item, index) => (
        <li key={index} className="space-y-1" data-testid={`missing-${item.code}`}>
          <p className="[overflow-wrap:anywhere]">
            {t(`appsAdmin.missing.${item.code}`, { name: item.name ?? "", operation: item.operation ?? "" })}
          </p>
          <Gesture {...props} item={item} />
        </li>
      ))}
    </ul>
  );
}

function Gesture({ item, ...props }: Gestures & { item: AppMissing }) {
  const { t } = useMessages();
  const { org, installation, onChanged } = props;
  const to = (href: string, label: string) => (
    <Link href={href} className="underline">
      {label}
    </Link>
  );
  const here = (run: (() => void) | undefined, label: string) =>
    run ? (
      <Button size="sm" onClick={run}>
        {label}
      </Button>
    ) : (
      to(customerHref(installation.slug), label)
    );

  switch (item.code) {
    case "setting":
      return here(props.onSettings, t("appsAdmin.fix.setting"));
    case "person":
      return here(props.onInvite && (() => props.onInvite!()), t("appsAdmin.fix.person"));
    case "group":
      return here(props.onInvite && (() => props.onInvite!(item.name ?? undefined)), t("appsAdmin.fix.group"));
    case "connector":
      return <Connector item={item} {...props} />;
    case "account_not_connected":
      // Their own gesture, from their app: an administrator connects nobody else's account.
      return to(installedConnectorHref(item.name ?? ""), t("appsAdmin.fix.openConnector"));
    case "connector_shared":
      return (
        <p>
          {t("appsAdmin.fix.shared")} {to(installedConnectorHref(item.name ?? ""), t("appsAdmin.fix.openConnector"))}
        </p>
      );
    case "operation_waits":
    case "sends_alone": {
      const words = { name: item.name ?? "", operation: item.operation ?? "" };
      return (
        <ConfirmedGesture
          ton="primary"
          question={t("appsAdmin.fix.afterPersonAsk", words)}
          confirmer={t("appsAdmin.fix.afterPerson")}
          action={async () => {
            await api.updateConnectorOperation(org, words.name, words.operation, { policy: "after_person" });
            onChanged();
          }}
        >
          {t("appsAdmin.fix.afterPerson")}
        </ConfirmedGesture>
      );
    }
    case "workflow":
      return installation.may_open ? (
        to(
          `${projectHref(installation.project.slug)}/workflows/${encodeURIComponent(item.name ?? "")}`,
          t("appsAdmin.fix.workflow"),
        )
      ) : (
        <ProjectAccess installation={installation} />
      );
    case "transcription":
      return to("/admin/apps#apps-settings", t("appsAdmin.fix.transcription"));
    case "mail_sender":
      return to("/admin/notifications", t("appsAdmin.fix.mail"));
  }
}

/** `plugin:<plugin>/<name>`, as `AppMissing.server` and `.profile` write it. */
const ofPlugin = (ref: string) => {
  const [plugin = "", name = ""] = ref.replace(/^plugin:/, "").replace(/@.*$/, "").split("/");
  return { plugin, name };
};

/**
 * The reserved instance under the name given (ADR 0393): created here, born closed to every other project.
 * One that exists is opened in the connectors' page, where its secrets are typed and go to the store.
 */
function Connector({ org, installation, item, onChanged }: Gestures & { item: AppMissing }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const name = item.name ?? "";
  const found = useQuery({
    queryKey: ["apps", org, "connector", name],
    queryFn: () => api.orgConnector(org, name),
    retry: false,
  });
  const absent = found.error instanceof ApiError && found.error.status === 404;
  const profiles = useQuery({
    queryKey: ["plugin-profiles", org],
    queryFn: () => api.pluginProfiles(org),
    enabled: absent && !item.server && Boolean(item.profile),
  });
  const wanted = item.profile ? ofPlugin(item.profile) : null;
  const servers = item.server
    ? [{ plugin: ofPlugin(item.server).plugin, server: ofPlugin(item.server).name }]
    : (profiles.data?.items.find((p) => p.plugin === wanted?.plugin && p.name === wanted.name)?.implementations ?? []);
  const [picked, setPicked] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (found.data)
    return (
      <Link href={installedConnectorHref(name)} className="underline">
        {t("appsAdmin.fix.secrets")}
      </Link>
    );
  if (!absent) return found.error ? <ErrorNote>{found.error.message}</ErrorNote> : null;
  const server = servers[picked];
  const need = name.startsWith(`${installation.slug}-`) ? name.slice(installation.slug.length + 1) : "";

  async function create() {
    if (!server) return;
    setBusy(true);
    setError(null);
    try {
      await api.createPluginServerInstance(org, server.plugin, server.server, {
        name,
        exclusive_project: installation.project.id,
        ...(need ? { serves_as: need } : {}),
      });
      await client.invalidateQueries({ queryKey: ["apps", org, "connector", name] });
      onChanged();
    } catch (cause) {
      setError(said(cause, t("appsAdmin.refused")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-1">
      {servers.length > 1 && (
        <Select
          className="w-auto"
          aria-label={t("appsAdmin.fix.server")}
          value={picked}
          onChange={(event) => setPicked(Number(event.target.value))}
        >
          {servers.map((each, index) => (
            <option key={index} value={index}>{`${each.plugin}/${each.server}`}</option>
          ))}
        </Select>
      )}
      {server ? (
        <Button size="sm" disabled={busy} onClick={() => void create()}>
          {t("appsAdmin.fix.create", { name })}
        </Button>
      ) : (
        <p>
          {t("appsAdmin.fix.noServer")}{" "}
          <Link href="/library/plugins" className="underline">
            {t("appsAdmin.getPlugins")}
          </Link>
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

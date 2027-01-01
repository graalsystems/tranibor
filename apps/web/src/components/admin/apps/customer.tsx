// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * One customer (S112-34): what is missing and its gestures, the app's people, settings, version, and the
 * ways out. Nothing here opens the customer's app or data by itself.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { AppInstallation, AppInvitationCreated } from "@tranibor/contracts/api";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import type { JsonSchema } from "@/components/schema-form";
import { Button, buttonClasses, Card, ErrorNote, ReadState } from "@/components/ui";
import { orgAppApi } from "@/lib/apps/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { ProjectAccess, projectHref, said, StatusBadge } from "./common";
import { InvitationLink, NOBODY, proposedRole, type Roles } from "./invite";
import { MissingList } from "./missing";
import { People, usePeople } from "./people";
import { UsageCard } from "./usage";

const EditCustomer = dynamic(() => import("./edit").then((m) => m.EditCustomer));

export function Customer({ org, slug }: { org: string; slug: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const one = useQuery({
    queryKey: ["apps", org, "one", slug],
    queryFn: () => orgAppApi.installation(org, slug),
    // An export being prepared is read again until it says how it ended.
    refetchInterval: (query) => (query.state.data?.latest_export?.status === "preparing" ? 5_000 : false),
  });
  const apps = useQuery({ queryKey: ["apps", org, "installable"], queryFn: () => orgAppApi.installable(org) });
  const [invitee, setInvitee] = useState(NOBODY);
  const [editing, setEditing] = useState(false);
  const installation = one.data;
  if (!installation) return <ReadState lecture={one} quoi={t("appsAdmin.customer.reading")} />;
  const app = apps.data?.items.find((a) => a.plugin === installation.plugin && a.app === installation.app);
  const roles: Roles = app?.roles ?? [];
  const reread = () => void client.invalidateQueries({ queryKey: ["apps", org] });
  const scrollTo = (id: string) => document.getElementById(id)?.scrollIntoView?.({ block: "start" });

  return (
    <div className="space-y-4">
      <header className="space-y-1 text-sm">
        <h2 className="flex flex-wrap items-center gap-2 text-lg font-medium">
          <span className="min-w-0 [overflow-wrap:anywhere]" data-verbatim>
            {installation.customer}
          </span>
          <StatusBadge status={installation.status} />
        </h2>
        <p className="flex flex-wrap gap-x-3">
          <span data-verbatim>{app?.display ?? `${installation.plugin}/${installation.app}`}</span>
          <span>{t("appsAdmin.customer.version", { version: installation.version })}</span>
          {installation.available_version && (
            <Link
              href={`/admin/apps/updates?app=${encodeURIComponent(`${installation.plugin}/${installation.app}`)}`}
              className="underline"
            >
              {t("appsAdmin.customer.newVersion", { version: installation.available_version })}
            </Link>
          )}
          {!installation.personal && <ProjectAccess installation={installation} />}
        </p>
        {installation.personal && <p>{t("appsAdmin.customer.personal")}</p>}
        {installation.address && (
          <p className="[overflow-wrap:anywhere]">
            {t("appsAdmin.customer.address")} <code className="select-all">{installation.address}</code>
          </p>
        )}
      </header>

      <Card title={t("appsAdmin.customer.missing")}>
        <MissingList
          org={org}
          installation={installation}
          onChanged={reread}
          onInvite={(role) => {
            setInvitee({ ...invitee, role: role ?? "" });
            scrollTo("apps-people");
          }}
          onSettings={() => {
            setEditing(true);
            scrollTo("apps-edit");
          }}
        />
      </Card>

      {!installation.personal && (
        <>
          <OwnView org={org} installation={installation} roles={roles} />
          <People org={org} slug={slug} roles={roles} invitee={invitee} onInvitee={setInvitee} />

          <Card id="apps-edit" data-testid="apps-edit" title={t("appsAdmin.edit.title")}>
            {editing && app ? (
              <EditCustomer org={org} installation={installation} schema={app.settings as JsonSchema} onSaved={reread} />
            ) : (
              <Button size="sm" disabled={!app} onClick={() => setEditing(true)}>
                {t("appsAdmin.edit.open")}
              </Button>
            )}
            {apps.error && <ErrorNote>{apps.error.message}</ErrorNote>}
          </Card>
        </>
      )}

      <UsageCard installation={installation} />

      <Access org={org} installation={installation} onChanged={reread} />
    </div>
  );
}

/** "See it as the owner": a link for who has access; else an invitation they give themselves, by their own gesture. */
function OwnView({ org, installation, roles }: { org: string; installation: AppInstallation; roles: Roles }) {
  const { t } = useMessages();
  const { me } = useSession();
  const client = useQueryClient();
  const people = usePeople(org, installation.slug);
  const [created, setCreated] = useState<AppInvitationCreated | null>(null);
  const [error, setError] = useState<string | null>(null);
  const mine = me?.email?.toLowerCase();
  const granted = people.data?.people.some((p) => p.email.toLowerCase() === mine);

  async function inviteMyself() {
    if (!me?.email) return;
    setError(null);
    try {
      setCreated(
        await orgAppApi.invite(org, installation.slug, {
          email: me.email,
          ...(me.display_name ? { display_name: me.display_name } : {}),
          role: proposedRole(roles),
        }),
      );
      await client.invalidateQueries({ queryKey: ["apps", org] });
    } catch (cause) {
      setError(said(cause, t("appsAdmin.refused")));
    }
  }

  return (
    <Card data-testid="apps-own" title={t("appsAdmin.own.title")}>
      <div className="space-y-2 text-sm">
        {!people.data && <ReadState lecture={people} quoi={t("appsAdmin.people.reading")} />}
        {granted && (
          <a
            href={`/a/${encodeURIComponent(org)}/${encodeURIComponent(installation.slug)}`}
            target="_blank"
            rel="noreferrer"
            className={buttonClasses("secondary", "sm")}
          >
            {t("appsAdmin.own.open")}
          </a>
        )}
        {people.data && !granted && (
          <>
            <p>{t("appsAdmin.own.noGrant")}</p>
            <Button size="sm" disabled={roles.length === 0 || !me?.email} onClick={() => void inviteMyself()}>
              {t("appsAdmin.own.invite")}
            </Button>
          </>
        )}
        {created && <InvitationLink created={created} />}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

function Access({ org, installation, onChanged }: { org: string; installation: AppInstallation; onChanged: () => void }) {
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const { slug, latest_export: asked } = installation;

  async function run(gesture: () => Promise<unknown>) {
    setError(null);
    try {
      await gesture();
      onChanged();
    } catch (cause) {
      setError(said(cause, t("appsAdmin.refused")));
    }
  }

  async function download(id: string) {
    const url = URL.createObjectURL(await orgAppApi.exportFile(org, slug, id));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${slug}-export.zip`;
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <Card data-testid="apps-access" title={t("appsAdmin.project.title")}>
      <div className="space-y-3 text-sm">
        {installation.status === "suspended" ? (
          <Button size="sm" onClick={() => void run(() => orgAppApi.updateInstallation(org, slug, { status: "ready" }))}>
            {t("appsAdmin.resume")}
          </Button>
        ) : (
          <ConfirmedGesture
            question={t("appsAdmin.suspendAsk")}
            confirmer={t("appsAdmin.suspend")}
            action={() => orgAppApi.updateInstallation(org, slug, { status: "suspended" })}
            onDone={onChanged}
          >
            {t("appsAdmin.suspend")}
          </ConfirmedGesture>
        )}

        {!installation.personal && (
          <div className="space-y-1">
            <h3 className="font-medium">{t("appsAdmin.export.title")}</h3>
            {asked && (
              <p role="status">{t(`appsAdmin.export.${asked.status}`, { when: relative(asked.asked_at) })}</p>
            )}
            {asked?.status === "ready" && (
              <Button size="sm" onClick={() => void run(() => download(asked.id))}>
                {t("appsAdmin.export.download")}
              </Button>
            )}{" "}
            {asked?.status !== "preparing" && (
              <Button size="sm" onClick={() => void run(() => orgAppApi.exportCustomer(org, slug))}>
                {t("appsAdmin.export.ask")}
              </Button>
            )}
          </div>
        )}

        <ConfirmedGesture
          tonDuBouton="danger"
          question={
            installation.personal ? (
              t("appsAdmin.removePersonalAsk")
            ) : (
            <>
              <span className="block">{t("appsAdmin.removeAsk", { project: installation.project.name })}</span>
              <span className="mt-1 block">{t("appsAdmin.removeErase", { slug: installation.project.slug })}</span>
              {installation.may_open && (
                <Link href={`${projectHref(installation.project.slug)}/settings/danger`} className="underline">
                  {t("appsAdmin.openProject")}
                </Link>
              )}
            </>
            )
          }
          confirmer={t("appsAdmin.removeConfirm")}
          action={async () => {
            await orgAppApi.removeInstallation(org, slug);
            client.removeQueries({ queryKey: ["apps", org] });
            router.push("/admin/apps");
          }}
        >
          {t("appsAdmin.removeCustomer")}
        </ConfirmedGesture>
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

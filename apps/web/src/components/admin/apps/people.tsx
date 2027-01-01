// SPDX-License-Identifier: Apache-2.0
"use client";

/** Who opens a customer's app, the invitations that wait, and a new one. */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Button, Card, ErrorNote, ReadState } from "@/components/ui";
import { orgAppApi } from "@/lib/apps/api";
import { relative, shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { said } from "./common";
import { InvitationLink, InviteFields, invitationOf, NOBODY, type Invitee, type Roles } from "./invite";
import type { AppInvitationCreated } from "@tranibor/contracts/api";

export const usePeople = (org: string, slug: string) =>
  useQuery({ queryKey: ["apps", org, "people", slug], queryFn: () => orgAppApi.people(org, slug) });

export function People({
  org,
  slug,
  roles,
  invitee,
  onInvitee,
}: {
  org: string;
  slug: string;
  roles: Roles;
  invitee: Invitee;
  onInvitee: (value: Invitee) => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const people = usePeople(org, slug);
  const [created, setCreated] = useState<AppInvitationCreated | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reread = () => client.invalidateQueries({ queryKey: ["apps", org] });
  const role = (name: string) => roles.find((r) => r.name === name)?.display ?? name;

  async function invite() {
    setError(null);
    try {
      setCreated(await orgAppApi.invite(org, slug, invitationOf(invitee, roles)));
      onInvitee(NOBODY);
      await reread();
    } catch (cause) {
      setError(said(cause, t("appsAdmin.refused")));
    }
  }

  return (
    <Card id="apps-people" data-testid="apps-people" title={t("appsAdmin.people.title")}>
      <div className="space-y-3 text-sm">
        {!people.data && <ReadState lecture={people} quoi={t("appsAdmin.people.reading")} />}
        {people.data?.people.length === 0 && <p>{t("appsAdmin.people.empty")}</p>}
        <ul className="space-y-2">
          {people.data?.people.map((person) => (
            <li key={person.id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="min-w-0 [overflow-wrap:anywhere]" data-verbatim>
                {person.display_name ? `${person.display_name} · ${person.email}` : person.email}
              </span>
              <span className="text-ink-muted">{role(person.role)}</span>
              {person.last_seen_at && (
                <span className="text-ink-muted">{t("appsAdmin.people.seen", { when: relative(person.last_seen_at) })}</span>
              )}
              {person.phone && <span className="text-ink-muted">{t("appsAdmin.people.phone")}</span>}
              <ConfirmedGesture
                question={t("appsAdmin.people.removeAsk", { email: person.email })}
                confirmer={t("appsAdmin.remove")}
                action={() => orgAppApi.removePerson(org, slug, person.id)}
                onDone={() => void reread()}
              >
                {t("appsAdmin.remove")}
              </ConfirmedGesture>
            </li>
          ))}
        </ul>
        {Boolean(people.data?.invitations.length) && (
          <>
            <h3 className="font-medium">{t("appsAdmin.people.invitations")}</h3>
            <ul className="space-y-2">
              {people.data!.invitations.map((invitation) => (
                <li key={invitation.id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="min-w-0 [overflow-wrap:anywhere]" data-verbatim>
                    {invitation.email}
                  </span>
                  <span className="text-ink-muted">{role(invitation.role)}</span>
                  <span className="text-ink-muted">{t("appsAdmin.people.expires", { when: shortDate(invitation.expires_at) })}</span>
                  <ConfirmedGesture
                    question={t("appsAdmin.people.revokeAsk", { email: invitation.email })}
                    confirmer={t("appsAdmin.people.revoke")}
                    action={() => orgAppApi.revokeInvitation(org, slug, invitation.id)}
                    onDone={() => void reread()}
                  >
                    {t("appsAdmin.people.revoke")}
                  </ConfirmedGesture>
                </li>
              ))}
            </ul>
          </>
        )}
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (invitee.email.trim()) void invite();
          }}
        >
          <InviteFields org={org} roles={roles} value={invitee} onChange={onInvitee} />
          <Button type="submit" size="sm" tone="primary" disabled={!invitee.email.trim()}>
            {t("appsAdmin.invite.invite")}
          </Button>
        </form>
        {error && <ErrorNote>{error}</ErrorNote>}
        {created && <InvitationLink created={created} />}
      </div>
    </Card>
  );
}

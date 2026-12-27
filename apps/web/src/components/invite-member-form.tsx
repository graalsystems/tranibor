// SPDX-License-Identifier: Apache-2.0
"use client";

import { MemberPicker, ProjectPicker } from "@/components/pickers/directory";
import { useId, useState } from "react";
import {
  PROJECT_ROLES,
  ROLE_LABEL_KEYS,
  ROLES,
  type Role,
} from "@/components/members";
import { Button, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { Membership } from "@/lib/types";

/**
 * Invites a person by e-mail (S30-06): on a project's page, to that project; from the organisation's
 * own invitation page (`/admin/members/new`, OR-1204-14), to the whole organisation or one of its
 * projects, picked from a list. `org_admin` is offered for the organisation only. `onInvited` receives
 * the membership the API wrote and the sentence that says it; `onRefused` what the API answered.
 */
export function InviteMemberForm({
  org,
  project,
  onInvited,
  onRefused,
}: {
  org: string;
  project?: string;
  onInvited: (membership: Membership, said: string) => void | Promise<void>;
  onRefused: (said: string) => void;
}) {
  const { t } = useMessages();
  const label = (role: Role) => t(ROLE_LABEL_KEYS[role]);
  const empty = { email: "", role: "contributor" as Role, project: project ?? "" };
  const [invite, setInvite] = useState(empty);
  const [busy, setBusy] = useState(false);
  const hint = useId();
  const roles: readonly Role[] = invite.project ? PROJECT_ROLES : ROLES;

  async function submit() {
    setBusy(true);
    try {
      const written = await api.addMember(org, {
        email: invite.email.trim(),
        role: invite.role,
        project_slug: invite.project || null,
      });
      const said = invite.project
        ? t("partsB.membersTable.invitedOn", {
            email: invite.email.trim(),
            role: label(invite.role),
            project: invite.project,
          })
        : t("partsB.membersTable.invited", {
            email: invite.email.trim(),
            role: label(invite.role),
          });
      setInvite(empty);
      await onInvited(written, said);
    } catch (cause) {
      onRefused(
        cause instanceof Error ? cause.message : t("partsB.membersTable.refused"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="flex flex-wrap items-end gap-2 text-sm"
      aria-label={t("partsB.membersTable.inviteForm")}
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <label className="flex min-w-0 flex-col gap-1">
        <span className="text-xs text-ink-muted">
          {t("partsB.membersTable.email")}
        </span>
        <MemberPicker
          org={org}
          by="email"
          free
          aria-label={t("partsB.membersTable.email")}
          value={invite.email}
          onChange={(email) => setInvite((i) => ({ ...i, email }))}
          placeholder="alice@example.org"
          className="w-64"
        />
      </label>
      {!project && (
        <label className="flex min-w-0 flex-col gap-1">
          <span className="text-xs text-ink-muted">
            {t("partsB.membersTable.scope")}
          </span>
          <ProjectPicker
            org={org}
            aria-label={t("partsB.membersTable.scope")}
            emptyLabel={t("partsB.membersTable.wholeOrg")}
            value={invite.project}
            onChange={(chosen) =>
              setInvite((i) => ({
                ...i,
                project: chosen,
                role:
                  chosen && i.role === "org_admin" ? "project_owner" : i.role,
              }))
            }
            className="w-64"
          />
        </label>
      )}
      <label className="flex min-w-0 flex-col gap-1">
        <span className="text-xs text-ink-muted">
          {t("partsB.membersTable.role")}
        </span>
        <Select
          aria-describedby={invite.project ? undefined : hint}
          value={invite.role}
          onChange={(event) =>
            setInvite((i) => ({ ...i, role: event.target.value as Role }))
          }
          className="w-auto"
        >
          {roles.map((role) => (
            <option key={role} value={role}>
              {label(role)}
            </option>
          ))}
        </Select>
      </label>
      <Button
        size="sm"
        tone="primary"
        type="submit"
        disabled={!invite.email.trim() || busy}
      >
        {t("partsB.membersTable.invite")}
      </Button>
      {!invite.project && (
        <p id={hint} className="basis-full text-xs text-ink-muted">
          {t("partsB.members.memberRoleHint")}
        </p>
      )}
    </form>
  );
}

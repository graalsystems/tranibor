// SPDX-License-Identifier: Apache-2.0
"use client";

/** Who is invited to an app, and the link given for them: shown once, with its QR code. */
import { useMemo, useState } from "react";
import type { AppInvitationCreate, AppInvitationCreated, InstallableApp } from "@tranibor/contracts/api";
import { MemberPicker } from "@/components/pickers/directory";
import { Button, Input, Select } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { encodeQr, qrPath, QUIET_ZONE } from "@/lib/qr";

export type Roles = InstallableApp["roles"];
export interface Invitee {
  email: string;
  name: string;
  role: string;
  mail: boolean;
}
export const NOBODY: Invitee = { email: "", name: "", role: "", mail: false };

/** The role proposed: the one the app calls `owner`, else its first. */
export const proposedRole = (roles: Roles): string =>
  (roles.find((r) => r.name === "owner") ?? roles[0])?.name ?? "";

export function invitationOf({ email, name, role, mail }: Invitee, roles: Roles): AppInvitationCreate {
  return {
    email: email.trim(),
    role: role || proposedRole(roles),
    ...(name.trim() ? { display_name: name.trim() } : {}),
    ...(mail ? { send_mail: true } : {}),
  };
}

export function InviteFields({
  org,
  roles,
  value,
  onChange,
}: {
  org: string;
  roles: Roles;
  value: Invitee;
  onChange: (value: Invitee) => void;
}) {
  const { t } = useMessages();
  return (
    <div className="grid gap-3 md:grid-cols-3">
      <label className="space-y-1">
        <span className="text-xs text-ink-muted">{t("appsAdmin.invite.email")}</span>
        {/* `free`: a customer's person is in no directory of the organisation, and is typed. */}
        <MemberPicker org={org} by="email" free value={value.email} onChange={(email) => onChange({ ...value, email })} />
      </label>
      <label className="space-y-1">
        <span className="text-xs text-ink-muted">{t("appsAdmin.invite.name")}</span>
        <Input maxLength={120} value={value.name} onChange={(event) => onChange({ ...value, name: event.target.value })} />
      </label>
      <label className="space-y-1">
        <span className="text-xs text-ink-muted">{t("appsAdmin.invite.role")}</span>
        <Select value={value.role || proposedRole(roles)} onChange={(event) => onChange({ ...value, role: event.target.value })}>
          {roles.map((role) => (
            <option key={role.name} value={role.name}>
              {role.display}
            </option>
          ))}
        </Select>
      </label>
      <label className="flex items-center gap-2 md:col-span-3">
        <input type="checkbox" checked={value.mail} onChange={(event) => onChange({ ...value, mail: event.target.checked })} />
        {t("appsAdmin.invite.mail")}
      </label>
    </div>
  );
}

export function InvitationLink({ created }: { created: AppInvitationCreated }) {
  const { t } = useMessages();
  const [copied, setCopied] = useState(false);
  const modules = useMemo(() => encodeQr(created.link), [created.link]);
  const side = modules.length + QUIET_ZONE * 2;
  return (
    <div className="space-y-2 rounded-md border border-line p-3 text-sm" data-testid="invitation-link">
      <p className="font-medium [overflow-wrap:anywhere]">
        {t("appsAdmin.invite.link", { email: created.invitation.email })}
      </p>
      <p className="text-ink-muted">
        {t("appsAdmin.invite.once")} {t(created.mailed ? "appsAdmin.invite.mailed" : "appsAdmin.invite.notMailed")}
      </p>
      <code className="block select-all break-all rounded bg-surface p-2">{created.link}</code>
      <Button
        size="sm"
        onClick={() => {
          // Plain HTTP has no clipboard: the link stays selectable above.
          void navigator.clipboard?.writeText(created.link).then(() => setCopied(true));
        }}
      >
        {t("appsAdmin.invite.copy")}
      </Button>
      {copied && <span role="status">{` ${t("appsAdmin.invite.copied")}`}</span>}
      <svg
        role="img"
        aria-label={t("appsAdmin.invite.qr")}
        viewBox={`0 0 ${side} ${side}`}
        shapeRendering="crispEdges"
        className="size-56 max-w-full rounded bg-white text-black"
      >
        <path d={qrPath(modules)} fill="currentColor" />
      </svg>
    </div>
  );
}

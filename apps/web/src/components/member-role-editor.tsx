// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Confirmation } from "@/components/confirmed-gesture";
import { ROLE_LABEL_KEYS, ROLES, rank, type Role } from "@/components/members";
import { Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";

/**
 * A member's organisation role, as an administrator changes it from the member's page (OR-1204-15): the
 * list of the organisation's roles, the change applied once confirmed (S23-07). It moved here from the
 * members' list, which is read-only (ADR 0265). The API refuses to lower the last administrator (409): the
 * confirmation shows its answer. The removal is in the page's own menu, away from this list (OR-1222-member-page).
 */
export function MemberRoleEditor({
  org,
  userId,
  email,
  role,
  isSelf,
  providerRole,
}: {
  org: string;
  userId: string;
  email: string;
  role: Role | null;
  isSelf: boolean;
  /** The role their identity provider sets at each sign-in, `null` when it sets none: said before it changes. */
  providerRole: Role | null;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const label = (r: Role) => t(ROLE_LABEL_KEYS[r]);
  const [chosen, setChosen] = useState<Role | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const hint = useId();
  const lowering = role != null && chosen != null && rank(chosen) < rank(role);

  async function refresh() {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["member-profile", org, userId] }),
      client.invalidateQueries({ queryKey: ["members", org] }),
    ]);
  }

  return (
    <div className="space-y-2">
      <Select
        aria-label={t("partsB.membersTable.roleOf", { email })}
        aria-describedby={hint}
        value={chosen ?? role ?? ""}
        onChange={(event) => {
          const next = event.target.value as Role;
          setSaid(null);
          setChosen(next === role ? null : next);
        }}
        className="w-auto"
      >
        {role == null && chosen == null && (
          <option value="">{t("partsB.membersTable.projectRolesOnly")}</option>
        )}
        {ROLES.map((r) => (
          <option key={r} value={r}>
            {label(r)}
          </option>
        ))}
      </Select>
      <p id={hint} className="max-w-sm text-xs text-ink-muted">
        {t("partsB.members.memberRoleHint")}
      </p>
      {chosen != null && (
        <div className="max-w-sm">
          <Confirmation
            ton={isSelf && lowering ? "danger" : "primary"}
            question={
              <>
                {isSelf && lowering && role
                  ? t("partsB.membersTable.lowerSelf", {
                      role: label(chosen),
                      current: label(role),
                    })
                  : t("partsB.membersTable.make", {
                      email,
                      role: label(chosen),
                    })}
                {providerRole && providerRole !== chosen && (
                  <span className="mt-1 block text-ink-muted">
                    {t("partsB.memberProfile.providerSetsRole", {
                      role: label(providerRole),
                    })}
                  </span>
                )}
              </>
            }
            confirmer={
              isSelf
                ? t("partsB.membersTable.confirmMe", { role: label(chosen) })
                : t("partsB.membersTable.confirm", {
                    email,
                    role: label(chosen),
                  })
            }
            action={async () => {
              await api.addMember(org, {
                email,
                role: chosen,
                project_slug: null,
              });
              setSaid(
                t("partsB.membersTable.isNow", { email, role: label(chosen) }),
              );
              await refresh();
            }}
            onDone={() => setChosen(null)}
            onAnnuler={() => setChosen(null)}
          />
        </div>
      )}
      {said && (
        <p className="text-sm" role="status">
          {said}
        </p>
      )}
    </div>
  );
}

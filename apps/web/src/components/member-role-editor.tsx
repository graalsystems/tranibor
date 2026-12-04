// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  Confirmation,
  ConfirmedGesture,
} from "@/components/confirmed-gesture";
import { ROLE_LABEL_KEYS, ROLES, rank, type Role } from "@/components/members";
import { Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";

/**
 * A member's organisation role, as an administrator changes it from the member's page (OR-1204-15): the
 * list of the organisation's roles, the change applied once confirmed (S23-07), and the removal from the
 * organisation. Both moved here from the members' list, which is read-only (ADR 0265). The API refuses to
 * remove or lower the last administrator (409): the confirmation shows its answer.
 */
export function MemberRoleEditor({
  org,
  userId,
  email,
  role,
  isSelf,
}: {
  org: string;
  userId: string;
  email: string;
  role: Role | null;
  isSelf: boolean;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  const label = (r: Role) => t(ROLE_LABEL_KEYS[r]);
  const [chosen, setChosen] = useState<Role | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const lowering = role != null && chosen != null && rank(chosen) < rank(role);

  async function refresh() {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["member-profile", org, userId] }),
      client.invalidateQueries({ queryKey: ["members", org] }),
    ]);
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Select
          aria-label={t("partsB.membersTable.roleOf", { email })}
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
        {role != null && (
          <ConfirmedGesture
            tonDuBouton="danger"
            question={
              isSelf
                ? t("partsB.memberProfile.removeSelfQuestion", { org })
                : t("partsB.memberProfile.removeQuestion", { email, org })
            }
            confirmer={t("partsB.memberProfile.remove")}
            action={async () => {
              await api.removeMember(org, userId, null);
              await client.invalidateQueries({ queryKey: ["members", org] });
              router.push("/admin/members");
            }}
          >
            {t("partsB.memberProfile.remove")}
          </ConfirmedGesture>
        )}
      </div>
      {chosen != null && (
        <div className="max-w-sm">
          <Confirmation
            ton={isSelf && lowering ? "danger" : "primary"}
            question={
              isSelf && lowering && role
                ? t("partsB.membersTable.lowerSelf", {
                    role: label(chosen),
                    current: label(role),
                  })
                : t("partsB.membersTable.make", { email, role: label(chosen) })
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

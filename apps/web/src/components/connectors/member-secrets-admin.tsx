// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Card, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";

/**
 * Who set their own secret for a connector whose server asks each member for one, and when (ADR 0278), for the
 * organisation's administrator: they delete one (a member who left, a token that leaked) and never read or write
 * one, which the API does not allow either.
 */
export function MemberSecretsAdmin({
  org,
  name,
}: {
  org: string;
  name: string;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const key = ["connector-member-secrets", org, name] as const;
  const held = useQuery({
    queryKey: key,
    queryFn: () => api.connectorMemberSecrets(org, name),
  });
  const titles = new Map(
    (held.data?.fields ?? []).map((field) => [field.name, field.title]),
  );
  const members = held.data?.members ?? [];
  return (
    <Card
      title={t("admin.memberSecrets.adminTitle")}
      id={`member-secrets-${name}`}
    >
      <p className="mb-3 text-xs text-ink-muted">
        {t("admin.memberSecrets.adminIntro")}
      </p>
      {held.isSuccess && members.length === 0 && (
        <p className="text-sm text-ink-muted">
          {t("admin.memberSecrets.adminNone")}
        </p>
      )}
      <ul className="space-y-3">
        {members.map((member) => (
          <li
            key={member.user_id}
            data-testid={`member-secrets-${member.email}`}
          >
            <p className="text-sm font-medium text-ink" data-verbatim>
              {member.display_name || member.email}
              {member.display_name ? (
                <span className="ml-2 font-normal text-ink-muted">
                  {member.email}
                </span>
              ) : null}
            </p>
            <ul className="mt-1 space-y-1">
              {member.fields.map((field) => (
                <li
                  key={field.name}
                  className="flex flex-wrap items-center gap-2 text-sm"
                >
                  <span data-verbatim>
                    {titles.get(field.name) ?? field.name}
                  </span>
                  <span className="text-xs text-ink-muted">
                    {t("admin.memberSecrets.setOn", {
                      when: relative(field.updated_at),
                    })}
                  </span>
                  <ConfirmedGesture
                    question={t("admin.memberSecrets.adminDeleteQuestion", {
                      field: titles.get(field.name) ?? field.name,
                      member: member.email,
                    })}
                    confirmer={t("admin.memberSecrets.delete")}
                    action={async () => {
                      await api.deleteMemberConnectorSecret(
                        org,
                        name,
                        member.user_id,
                        field.name,
                      );
                      await client.invalidateQueries({ queryKey: key });
                    }}
                  >
                    {t("admin.memberSecrets.delete")}
                  </ConfirmedGesture>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
      <ReadState lecture={held} quoi={t("admin.memberSecrets.adminReading")} />
    </Card>
  );
}

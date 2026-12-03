// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { translate, useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { useMemberPicker } from "@/lib/member-pages";
import { canReassignRequests } from "@/lib/memberships";
import type { HumanRequest, HumanRequestAssignee } from "@/lib/types";

const english: Translate = (key, values) => translate("en", key, values);

/** Who a waiting request is addressed to, in words: a person, a group, or a person first (ADR 0153). */
export function assigneeInWords(
  assignee: HumanRequestAssignee | null | undefined,
  t: Translate = english,
): string | null {
  if (!assignee) return null;
  const { user, group } = assignee;
  if (user && group)
    return t("workflow.assignee.userThenGroup", { user, group });
  if (user) return user;
  if (group) return t("workflow.assignee.group", { group });
  return null;
}

/**
 * "Assigned to …" on a waiting human request (ADR 0153), and, for an organisation administrator,
 * "Reassign": a person of the organisation, a group, or both, with a reason kept in the audit log. The
 * API stays the judge — a person outside the organisation, a request already decided are refused there,
 * and the refusal is shown here.
 */
export function RequestAssignee({
  slug,
  itemId,
  request,
  onDone,
}: {
  slug: string;
  itemId: string;
  request: Pick<HumanRequest, "id" | "assignee" | "decided_at">;
  onDone: () => unknown;
}) {
  const { t } = useMessages();
  const id = useId();
  const me = useQuery({
    queryKey: ["me"],
    queryFn: () => api.me(),
    retry: false,
  });
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const org = project.data?.org ?? "";
  const admin =
    !!me.data && !!org && canReassignRequests(me.data.memberships ?? [], org);
  // The person is searched on the server (`q`); the select shows its first page (ADR 0206).
  const [search, setSearch] = useState("");
  const members = useMemberPicker(org, search.trim(), admin);
  const [user, setUser] = useState("");
  const [group, setGroup] = useState("");

  const who = assigneeInWords(request.assignee, t);
  const emails = [
    ...new Set(
      members.rows.map((m) => m.email).filter((e): e is string => !!e),
    ),
  ].sort();

  return (
    <div
      className="mb-3 flex flex-wrap items-center gap-2 text-sm"
      data-testid="request-assignee"
    >
      {who && (
        <span>
          {t("workflow.assignee.assignedTo")} <strong>{who}</strong>
          {request.assignee?.reassigned ? (
            <span className="text-ink-muted">
              {t("workflow.assignee.reassigned")}
            </span>
          ) : null}
        </span>
      )}
      {admin && !request.decided_at && (
        <ConfirmedGesture
          ton="primary"
          question={
            <span className="flex flex-wrap items-end gap-2">
              <Input
                aria-label={t("workflow.assignee.search")}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder={t("workflow.assignee.searchPlaceholder")}
                className="w-auto"
              />
              <label className="flex flex-col gap-1">
                <span className="text-xs text-ink-muted">
                  {t("workflow.assignee.person")}
                </span>
                <Select
                  id={`${id}-user`}
                  aria-label={t("workflow.assignee.person")}
                  value={user}
                  onChange={(event) => setUser(event.target.value)}
                  className="w-auto"
                >
                  <option value="">{t("workflow.assignee.nobody")}</option>
                  {emails.map((email) => (
                    <option key={email} value={email}>
                      {email}
                    </option>
                  ))}
                </Select>
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-xs text-ink-muted">
                  {t("workflow.assignee.groupLabel")}
                </span>
                <Input
                  aria-label={t("workflow.assignee.groupLabel")}
                  value={group}
                  onChange={(event) => setGroup(event.target.value)}
                  placeholder="release-captains"
                  className="w-auto"
                />
              </label>
              <span className="block basis-full text-ink-muted">
                {t("workflow.assignee.both")}
              </span>
            </span>
          }
          confirmer={t("workflow.assignee.reassign")}
          reason={{ label: t("workflow.assignee.why"), required: true }}
          action={(reason) => {
            if (!user && !group.trim())
              return Promise.reject(new Error(t("workflow.assignee.choose")));
            return api.reassign(itemId, request.id, {
              user: user || null,
              group: group.trim() || null,
              reason,
            });
          }}
          onDone={() => {
            setUser("");
            setGroup("");
            void onDone();
          }}
        >
          {t("workflow.assignee.reassign")}
        </ConfirmedGesture>
      )}
    </div>
  );
}

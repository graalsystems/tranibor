// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useMemberPicker } from "@/lib/member-pages";

/** Who a grant may name: a member picked from the organisation, a person by their address, a group, a project, everyone. */
export type SubjectKind = "user" | "email" | "group" | "project" | "org";

/**
 * The picker of a grant's subject (S42-11, ADR 0081; S95-07, ADR 0295 §7): what kind of subject, then the subject
 * itself. A member is picked by searching the server (`q`), never from the whole organisation in the browser (ADR
 * 0206); a project from those the person reads; a group and an address are typed. One picker for everything shared
 * by grant: a knowledge base's grants and an artifact's use it, each with the kinds it takes.
 *
 * It renders its controls side by side and nothing around them: whoever uses it lays them out with its own button.
 */
export function SubjectPicker({
  org,
  kinds,
  kind,
  subject,
  label,
  enabled = true,
  onKind,
  onSubject,
}: {
  org: string;
  /** The kinds offered, in the order shown. */
  kinds: readonly SubjectKind[];
  kind: SubjectKind;
  /** A member's id, an address, a group's name or a project's slug; nothing to choose for the organisation. */
  subject: string;
  /** The accessible name of the kind's select: "Grant to", "Share with". */
  label: string;
  /** False while nobody may name a subject: nothing is asked of the server. */
  enabled?: boolean;
  onKind: (kind: SubjectKind) => void;
  onSubject: (subject: string) => void;
}) {
  const { t } = useMessages();
  const [memberSearch, setMemberSearch] = useState("");
  const members = useMemberPicker(org, memberSearch.trim(), enabled && kind === "user");
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
    enabled: enabled && kind === "project",
  });
  const memberRows = [...new Map(members.rows.filter((m) => m.user_id).map((m) => [m.user_id, m])).values()];
  return (
    <>
      <Select aria-label={label} value={kind} disabled={!enabled} onChange={(event) => onKind(event.target.value as SubjectKind)} className="w-36">
        {kinds.map((each) => (
          <option key={each} value={each}>
            {t(`partsA.knowledgeAccess.kind.${each}`)}
          </option>
        ))}
      </Select>
      {kind === "user" ? (
        <>
          <Input
            aria-label={t("partsA.knowledgeAccess.searchMembers")}
            value={memberSearch}
            disabled={!enabled}
            onChange={(event) => setMemberSearch(event.target.value)}
            placeholder={t("partsA.knowledgeAccess.searchByEmail")}
            className="w-44"
          />
          <Select aria-label={t("partsA.knowledgeAccess.member")} value={subject} disabled={!enabled} onChange={(event) => onSubject(event.target.value)} className="w-56">
            <option value="">{members.hasMore ? t("partsA.knowledgeAccess.chooseMemberNarrow") : t("partsA.knowledgeAccess.chooseMember")}</option>
            {memberRows.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.email ?? m.user_id}
              </option>
            ))}
          </Select>
        </>
      ) : kind === "project" ? (
        <Select aria-label={t("partsA.knowledgeAccess.project")} value={subject} disabled={!enabled} onChange={(event) => onSubject(event.target.value)} className="w-56">
          <option value="">{t("partsA.knowledgeAccess.chooseProject")}</option>
          {(projects.data?.items ?? []).map((p) => (
            <option key={p.slug} value={p.slug}>
              {p.name ?? p.slug}
            </option>
          ))}
        </Select>
      ) : kind === "org" ? (
        <span className="self-center text-xs text-ink-muted">{t("partsA.knowledgeAccess.everyMember")}</span>
      ) : (
        <Input
          aria-label={kind === "email" ? t("partsA.knowledgeAccess.email") : t("partsA.knowledgeAccess.group")}
          value={subject}
          disabled={!enabled}
          placeholder={kind === "email" ? "ana@example.com" : t("partsA.knowledgeAccess.idpGroup")}
          onChange={(event) => onSubject(event.target.value)}
          className="w-56"
        />
      )}
    </>
  );
}

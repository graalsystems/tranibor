// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Lock } from "lucide-react";
import {
  Badge,
  Card,
  ErrorNote,
  Input,
  Select,
  buttonClasses,
  type Tone,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useMemberPicker } from "@/lib/member-pages";
import {
  GRANT_ROLES,
  grantKey,
  grantName,
  grantsBody,
  permissionsOf,
  readersLabel,
  roleHint,
} from "@/lib/knowledge";
import type { KnowledgeBase, KnowledgeGrant } from "@/lib/types";

type Kind = KnowledgeGrant["subject_type"] | "email";

/** A role's pill: reading is plain, feeding is informational blue, owning is the accent. */
const ROLE_TONE: Record<KnowledgeGrant["role"], Tone> = {
  viewer: "neutral",
  editor: "info",
  owner: "accent",
};

/** The list a base's grants edit: copied from the server's, replaced as a whole on save. */
function initial(base: KnowledgeBase): KnowledgeGrant[] {
  return (base.grants ?? []).map((g) => ({ ...g }));
}

/**
 * Who may do what with one knowledge base (S42-11, ADR 0081). The reach says which runs are served
 * it; the grants below give people a role on it. Every button follows the server's `can`: an
 * administrator or an owner of the owning project widens the reach and restricts the base, whoever may share edits the grants.
 */
export function KnowledgeAccess({
  org,
  base,
  onChange,
}: {
  org: string;
  base: KnowledgeBase;
  onChange: () => void;
}) {
  const can = permissionsOf(base);
  const [draft, setDraft] = useState<KnowledgeGrant[]>(() => initial(base));
  const [seen, setSeen] = useState(JSON.stringify(base.grants ?? []));
  const [kind, setKind] = useState<Kind>("user");
  const [subject, setSubject] = useState("");
  const [role, setRole] = useState<KnowledgeGrant["role"]>("viewer");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [restricted, setRestricted] = useState(Boolean(base.restricted));
  const [hidden, setHidden] = useState(Boolean(base.hidden_from_ask));
  const { t } = useMessages();
  // The list follows the server's after a save (or another person's), unless someone is editing it.
  const fromServer = JSON.stringify(base.grants ?? []);
  if (fromServer !== seen) {
    setSeen(fromServer);
    setDraft(initial(base));
  }
  // A member is picked by searching the server (`q`), never from the whole organisation in the browser (ADR 0206).
  const [memberSearch, setMemberSearch] = useState("");
  const members = useMemberPicker(
    org,
    memberSearch.trim(),
    can.share && kind === "user",
  );
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
    enabled: can.share && kind === "project",
  });
  const dirty =
    JSON.stringify(grantsBody(draft)) !==
    JSON.stringify(grantsBody(base.grants ?? []));

  function add() {
    const value = subject.trim();
    if (!value) return;
    const grant: KnowledgeGrant = {
      subject_type: kind === "email" ? "user" : kind,
      subject: kind === "email" ? value.toLowerCase() : value,
      role,
    };
    setDraft((list) => [
      ...list.filter((g) => grantKey(g) !== grantKey(grant)),
      grant,
    ]);
    setSubject("");
  }
  async function save() {
    setError(null);
    setNotice(null);
    try {
      await api.putKnowledgeGrants(org, base.slug, grantsBody(draft));
      setNotice(t("partsA.knowledgeAccess.saved"));
      onChange();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.Refused"),
      );
    }
  }
  async function saveRestricted(next: boolean) {
    setError(null);
    setRestricted(next);
    try {
      await api.updateKnowledgeBase(org, base.slug, { restricted: next });
      onChange();
    } catch (cause) {
      setRestricted(!next);
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.Refused"),
      );
    }
  }

  async function saveHidden(next: boolean) {
    setError(null);
    setHidden(next);
    try {
      await api.updateKnowledgeBase(org, base.slug, { hidden_from_ask: next });
      onChange();
    } catch (cause) {
      setHidden(!next);
      setError(
        t("askReach.saveFailed", {
          reason:
            cause instanceof Error ? cause.message : t("partsA.common.Refused"),
        }),
      );
    }
  }

  const readers = readersLabel(base);
  const memberRows = [
    ...new Map(
      members.rows.filter((m) => m.user_id).map((m) => [m.user_id, m]),
    ).values(),
  ];
  return (
    <Card title={t("partsA.knowledgeAccess.title")}>
      <div className="space-y-4 text-sm" data-testid="knowledge-access">
        <div
          className="flex flex-wrap items-start gap-2"
          data-testid="knowledge-readable"
        >
          {readers.open ? (
            <Badge tone="ok">{t("partsA.knowledge.open")}</Badge>
          ) : (
            <Badge tone="warn" dot={false}>
              <Lock aria-hidden className="size-3" strokeWidth={2} />
              {t("partsA.knowledge.restricted")}
            </Badge>
          )}
          <span className="min-w-0 flex-1">
            <span className="text-ink-muted">
              {t("partsA.knowledgeAccess.whoReads")}{" "}
            </span>
            {readers.text}
          </span>
          {base.my_role && (
            <Badge tone="neutral" title={roleHint(base.my_role)}>
              {t("partsA.knowledgeAccess.you", { role: base.my_role })}
            </Badge>
          )}
        </div>
        {base.owner_project && (
          <p className="text-ink-muted">
            {t("partsA.knowledgeAccess.ownedBy", {
              project: base.owner_project,
            })}
          </p>
        )}
        {can.widen ? (
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={restricted}
              onChange={(event) => void saveRestricted(event.target.checked)}
            />
            {t("partsA.knowledgeAccess.restrictedLabel")}
          </label>
        ) : (
          <p className="text-ink-muted">
            {t("partsA.knowledgeAccess.cannotWiden")}
          </p>
        )}
        {can.hide_from_ask ? (
          <label
            className="flex items-center gap-2"
            data-testid="knowledge-hidden-from-ask"
          >
            <input
              type="checkbox"
              checked={hidden}
              onChange={(event) => void saveHidden(event.target.checked)}
            />
            {t("askReach.hidden")}
          </label>
        ) : null}
        {can.share ? (
          <div className="space-y-3">
            {draft.length === 0 ? (
              <p className="text-ink-muted" data-testid="knowledge-no-grants">
                {t("partsA.knowledgeAccess.noGrants")}
              </p>
            ) : (
              <table className="w-full" data-testid="knowledge-grants">
                <thead className="text-left text-xs text-ink-muted">
                  <tr>
                    <th className="py-1 font-normal">
                      {t("partsA.knowledgeAccess.who")}
                    </th>
                    <th className="py-1 font-normal">
                      {t("partsA.knowledgeAccess.role")}
                    </th>
                    <th className="py-1 font-normal" />
                  </tr>
                </thead>
                <tbody>
                  {draft.map((grant) => (
                    <tr key={grantKey(grant)} className="border-t border-line">
                      <td className="py-2">
                        <span className="font-medium">{grantName(grant)}</span>{" "}
                        <span className="text-xs text-ink-muted">
                          {grant.subject_type}
                        </span>
                        {grant.pending && (
                          <Badge tone="neutral" className="ml-2">
                            {t("partsA.knowledgeAccess.pending")}
                          </Badge>
                        )}
                      </td>
                      <td className="py-2">
                        <Select
                          className="w-28"
                          aria-label={t("partsA.knowledgeAccess.roleOf", {
                            name: grantName(grant),
                          })}
                          value={grant.role}
                          title={roleHint(grant.role)}
                          onChange={(event) =>
                            setDraft((list) =>
                              list.map((g) =>
                                grantKey(g) === grantKey(grant)
                                  ? {
                                      ...g,
                                      role: event.target
                                        .value as KnowledgeGrant["role"],
                                    }
                                  : g,
                              ),
                            )
                          }
                        >
                          {GRANT_ROLES.map((r) => (
                            <option key={r} value={r}>
                              {r}
                            </option>
                          ))}
                        </Select>
                        <span className="mt-0.5 block text-xs text-ink-muted">
                          {roleHint(grant.role)}
                        </span>
                      </td>
                      <td className="py-2 text-right">
                        <button
                          type="button"
                          className={buttonClasses("danger", "sm")}
                          aria-label={t("partsA.knowledgeAccess.removeNamed", {
                            name: grantName(grant),
                          })}
                          onClick={() =>
                            setDraft((list) =>
                              list.filter(
                                (g) => grantKey(g) !== grantKey(grant),
                              ),
                            )
                          }
                        >
                          {t("partsA.knowledgeAccess.remove")}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div className="flex flex-wrap items-end gap-2">
              <Select
                aria-label={t("partsA.knowledgeAccess.grantTo")}
                value={kind}
                onChange={(event) => {
                  setKind(event.target.value as Kind);
                  setSubject("");
                }}
                className="w-36"
              >
                <option value="user">
                  {t("partsA.knowledgeAccess.kind.user")}
                </option>
                <option value="email">
                  {t("partsA.knowledgeAccess.kind.email")}
                </option>
                <option value="group">
                  {t("partsA.knowledgeAccess.kind.group")}
                </option>
                <option value="project">
                  {t("partsA.knowledgeAccess.kind.project")}
                </option>
              </Select>
              {kind === "user" ? (
                <>
                  <Input
                    aria-label={t("partsA.knowledgeAccess.searchMembers")}
                    value={memberSearch}
                    onChange={(event) => setMemberSearch(event.target.value)}
                    placeholder={t("partsA.knowledgeAccess.searchByEmail")}
                    className="w-44"
                  />
                  <Select
                    aria-label={t("partsA.knowledgeAccess.member")}
                    value={subject}
                    onChange={(event) => setSubject(event.target.value)}
                    className="w-56"
                  >
                    <option value="">
                      {members.hasMore
                        ? t("partsA.knowledgeAccess.chooseMemberNarrow")
                        : t("partsA.knowledgeAccess.chooseMember")}
                    </option>
                    {memberRows.map((m) => (
                      <option key={m.user_id} value={m.user_id}>
                        {m.email ?? m.user_id}
                      </option>
                    ))}
                  </Select>
                </>
              ) : kind === "project" ? (
                <Select
                  aria-label={t("partsA.knowledgeAccess.project")}
                  value={subject}
                  onChange={(event) => setSubject(event.target.value)}
                  className="w-56"
                >
                  <option value="">
                    {t("partsA.knowledgeAccess.chooseProject")}
                  </option>
                  {(projects.data?.items ?? []).map((p) => (
                    <option key={p.slug} value={p.slug}>
                      {p.name ?? p.slug}
                    </option>
                  ))}
                </Select>
              ) : (
                <Input
                  aria-label={
                    kind === "email"
                      ? t("partsA.knowledgeAccess.email")
                      : t("partsA.knowledgeAccess.group")
                  }
                  value={subject}
                  placeholder={
                    kind === "email"
                      ? "ana@example.com"
                      : t("partsA.knowledgeAccess.idpGroup")
                  }
                  onChange={(event) => setSubject(event.target.value)}
                  className="w-56"
                />
              )}
              <Select
                aria-label={t("partsA.knowledgeAccess.role")}
                value={role}
                onChange={(event) =>
                  setRole(event.target.value as KnowledgeGrant["role"])
                }
                className="w-28"
              >
                {GRANT_ROLES.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </Select>
              <button
                type="button"
                className={buttonClasses("secondary", "sm")}
                onClick={add}
                disabled={!subject.trim()}
              >
                {t("partsA.common.add")}
              </button>
              <button
                type="button"
                className={buttonClasses("primary", "sm")}
                onClick={() => void save()}
                disabled={!dirty}
              >
                {t("partsA.knowledgeAccess.save")}
              </button>
            </div>
            <ul
              className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted"
              data-testid="knowledge-role-legend"
            >
              {GRANT_ROLES.map((r) => (
                <li key={r} className="inline-flex items-center gap-1.5">
                  <Badge tone={ROLE_TONE[r]}>{r}</Badge>
                  {roleHint(r)}
                </li>
              ))}
            </ul>
            <p className="text-xs text-ink-muted">
              {t("partsA.knowledgeAccess.projectGrant")}
            </p>
          </div>
        ) : (
          <p className="text-ink-muted">
            {t("partsA.knowledgeAccess.ownersOnly")}
          </p>
        )}
        {notice && <p role="status">{notice}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

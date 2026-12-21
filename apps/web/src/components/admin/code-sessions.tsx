// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { StopWithReason } from "@/components/activity/stop";
import { Button, Card, Empty, ErrorNote, Input, ReadState, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { relative, usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { CodeSessionDto } from "@/lib/types";

/** The defaults the server applies while the organisation chose nothing (ADR 0344). */
export const DEFAULT_BUDGET_USD = 20;
export const DEFAULT_MAX_HOURS = 8;
export const MAX_HOURS = 12;

/** What a code session spent: a figure when the ledger knows it, "—" when it does not (a subscription), never a zero. */
export function sessionSpend(session: Pick<CodeSessionDto, "spent_usd">): string {
  return session.spent_usd == null ? "—" : usd(session.spent_usd);
}

/**
 * Whether people may open code sessions on the organisation's projects, the budget of the model key a session
 * mints and the longest a session lasts (ADR 0344). Saved with `PATCH /orgs/{org}`; the API reads the setting at
 * every opening, so a change never touches a session already open. Off until an administrator turns it on.
 */
export function CodeSessionsSettingCard({ org, canEdit }: { org: string; canEdit: boolean }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const { orgs } = useSession();
  const stored = (orgs ?? []).find((o) => o.slug === org);
  const storedOn = stored?.code_sessions === "on" ? "on" : "off";
  const storedBudget = stored?.code_session_budget_usd ?? DEFAULT_BUDGET_USD;
  const storedHours = stored?.code_session_max_hours ?? DEFAULT_MAX_HOURS;
  const [on, setOn] = useState<"on" | "off" | null>(null);
  const [budget, setBudget] = useState<string | null>(null);
  const [hours, setHours] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const shownOn = on ?? storedOn;
  const shownBudget = budget ?? String(storedBudget);
  const shownHours = hours ?? String(storedHours);
  const dirty = on !== null || budget !== null || hours !== null;

  async function save() {
    setError(null);
    setSaved(false);
    const usdValue = Number(shownBudget);
    const hoursValue = Number(shownHours);
    if (!Number.isFinite(usdValue) || usdValue <= 0 || !Number.isInteger(hoursValue) || hoursValue < 1 || hoursValue > MAX_HOURS) {
      setError(t("admin.codeSessions.invalid"));
      return;
    }
    try {
      await api.updateOrg(org, {
        code_sessions: shownOn,
        code_session_budget_usd: usdValue,
        code_session_max_hours: hoursValue,
      });
      await client.invalidateQueries({ queryKey: ["orgs"] });
      setOn(null);
      setBudget(null);
      setHours(null);
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("admin.policyCeiling.refused"));
    }
  }

  return (
    <Card id="code-sessions" title={t("admin.codeSessions.title")}>
      <form
        className="space-y-3 text-sm"
        data-testid="org-code-sessions"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit) void save();
        }}
      >
        <p className="text-ink-muted">{t("admin.codeSessions.intro")}</p>
        <p className="text-ink-muted" data-testid="code-sessions-guarantee">
          {t("admin.codeSessions.guarantee")}
        </p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.codeSessions.setting")}</span>
            <Select
              value={shownOn}
              disabled={!canEdit}
              onChange={(event) => {
                setOn(event.target.value === "on" ? "on" : "off");
                setSaved(false);
              }}
            >
              <option value="off">{t("admin.codeSessions.option.off")}</option>
              <option value="on">{t("admin.codeSessions.option.on")}</option>
            </Select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.codeSessions.budget")}</span>
            <Input
              type="number"
              min={0}
              step="0.5"
              className="w-32"
              value={shownBudget}
              disabled={!canEdit}
              onChange={(event) => {
                setBudget(event.target.value);
                setSaved(false);
              }}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">{t("admin.codeSessions.hours")}</span>
            <Input
              type="number"
              min={1}
              max={MAX_HOURS}
              step={1}
              className="w-32"
              value={shownHours}
              disabled={!canEdit}
              onChange={(event) => {
                setHours(event.target.value);
                setSaved(false);
              }}
            />
          </label>
          {canEdit && (
            <Button size="sm" tone="primary" type="submit" disabled={!dirty}>
              {t("admin.codeSessions.save")}
            </Button>
          )}
        </div>
        {!canEdit && <p className="text-xs text-ink-muted">{t("admin.common.onlyOrgAdmin")}</p>}
        {saved && <p className="text-xs text-ink-muted">{t("admin.codeSessions.saved")}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}

/**
 * The organisation's open code sessions, newest first, each with **Revoke**: an organisation administrator, or a
 * maintainer of the session's project, ends it at once and says why (the reason is required and audited). The API
 * answers 403 to anyone who governs no project, which is shown as it is.
 */
export function OpenCodeSessionsCard({ org }: { org: string }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const list = useQuery({
    queryKey: ["code-sessions", org, "open"],
    queryFn: () => api.listOrgCodeSessions(org, { status: "open" }),
    retry: false,
  });
  return (
    <Card id="open-code-sessions" title={t("admin.codeSessions.open")}>
      {!list.data ? (
        <ReadState lecture={list} quoi={t("admin.codeSessions.reading")} />
      ) : list.data.items.length === 0 ? (
        <Empty>{t("admin.codeSessions.none")}</Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm" data-testid="open-code-sessions">
            <thead className="text-xs text-ink-muted">
              <tr>
                <th className="py-1 pr-3 font-normal">{t("admin.codeSessions.person")}</th>
                <th className="py-1 pr-3 font-normal">{t("admin.codeSessions.project")}</th>
                <th className="py-1 pr-3 font-normal">{t("admin.codeSessions.item")}</th>
                <th className="py-1 pr-3 font-normal">{t("admin.codeSessions.tool")}</th>
                <th className="py-1 pr-3 font-normal">{t("admin.codeSessions.credential")}</th>
                <th className="py-1 pr-3 font-normal">{t("admin.codeSessions.opened")}</th>
                <th className="py-1 pr-3 text-right font-normal">{t("admin.codeSessions.spent")}</th>
                <th className="py-1" />
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((session) => (
                <tr key={session.id} data-testid="code-session" data-session={session.id} className="border-t border-line">
                  <td className="py-2 pr-3" data-verbatim>
                    {session.user_display ?? session.user_id}
                  </td>
                  <td className="py-2 pr-3" data-verbatim>
                    {session.project}
                  </td>
                  <td className="py-2 pr-3" data-verbatim>
                    {session.work_item_key && session.work_item_id ? (
                      <Link
                        href={`/p/${encodeURIComponent(session.project)}/items/${encodeURIComponent(session.work_item_id)}`}
                        className="hover:underline"
                      >
                        {session.work_item_key}
                      </Link>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="py-2 pr-3 font-mono text-xs" data-verbatim>
                    {session.tool}
                  </td>
                  <td className="py-2 pr-3">{t(`shell.activity.credential.${session.credential}`)}</td>
                  <td className="py-2 pr-3 text-ink-muted">{relative(session.opened_at)}</td>
                  <td className="py-2 pr-3 text-right font-mono text-xs tabular-nums" data-testid="code-session-spend">
                    {sessionSpend(session)}
                  </td>
                  <td className="py-2 text-right">
                    <StopWithReason
                      question={
                        <>
                          {t("shell.activity.revokeBefore")} {t("admin.codeSessions.revokeOf")}{" "}
                          <strong data-verbatim>{session.user_display ?? session.user_id}</strong>{" "}
                          {t("admin.codeSessions.revokeQuestion")}
                        </>
                      }
                      confirm={t("admin.codeSessions.revokeConfirm")}
                      action={(reason) => api.revokeCodeSession(org, session.id, reason)}
                      onDone={() => {
                        void client.invalidateQueries({ queryKey: ["code-sessions", org] });
                        void client.invalidateQueries({ queryKey: ["activity"] });
                      }}
                    >
                      {t("admin.codeSessions.revoke")}
                    </StopWithReason>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

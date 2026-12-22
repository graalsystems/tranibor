// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSyncExternalStore } from "react";
import { rich } from "@/components/assistants/rich";
import { CommandLine } from "@/components/code/command-line";
import { OrgPageHeader } from "@/components/org-page-header";
import {
  Alert,
  Badge,
  Card,
  Empty,
  ReadState,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
  type Tone,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useCodeSessionsSetting } from "@/lib/code-sessions";
import { duration, usd } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { CodeSessionDto } from "@/lib/types";

const NEVER_CHANGES = () => () => undefined;
const STATUS_TONE: Record<CodeSessionDto["status"], Tone> = {
  open: "running",
  closed: "succeeded",
  expired: "neutral",
  revoked: "warn",
  failed: "failed",
};

/** What a session lasted, to the minute: open ones until now. */
function lasted(session: CodeSessionDto): string {
  const end = session.closed_at
    ? new Date(session.closed_at).getTime()
    : Date.now();
  return duration(
    Math.max(0, (end - new Date(session.opened_at).getTime()) / 1000),
  );
}

/** The door Code (S104-23, ADR 0344): what a code session is, how to open one, and the person's own sessions. */
export function CodePage() {
  const { t } = useMessages();
  const { org, me } = useSession();
  const setting = useCodeSessionsSetting();
  // The console's own origin; nothing on the server, which has no browser.
  const origin = useSyncExternalStore(
    NEVER_CHANGES,
    () => window.location.origin,
    () => "",
  );
  const sessions = useQuery({
    queryKey: ["my-code-sessions", org],
    queryFn: () => api.listMyCodeSessions(org),
    enabled: setting.on,
  });
  const admin = (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );

  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("shell.code.title")}
        description={t("shell.code.description")}
      />
      {!setting.known ? (
        <Empty>{t("shell.code.reading")}</Empty>
      ) : !setting.on ? (
        <Alert tone="neutral" title={t("shell.code.off.title")}>
          <span data-testid="code-sessions-off">
            {admin
              ? rich(t("shell.code.off.admin"), {
                  link: (
                    <Link href="/admin/code-sessions" className="underline">
                      {t("shell.nav.admin")} &gt; {t("shell.nav.codeSessions")}
                    </Link>
                  ),
                })
              : t("shell.code.off.member")}
          </span>
        </Alert>
      ) : (
        <>
          <Card title={t("shell.code.start")}>
            <ol className="space-y-3 text-sm">
              <li className="space-y-1">
                <p>{t("shell.code.step.install")}</p>
                <CommandLine
                  command={`curl -fsSL ${origin}/cli/install.sh | sh`}
                  what={t("shell.code.step.install")}
                  testId="code-install"
                />
              </li>
              <li className="space-y-1">
                <p>{t("shell.code.step.login")}</p>
                <CommandLine
                  command="tranibor login"
                  what={t("shell.code.step.login")}
                  testId="code-login"
                />
              </li>
              <li className="space-y-1">
                <p>{t("shell.code.step.project")}</p>
                <CommandLine
                  command="tranibor code --project <slug>"
                  what={t("shell.code.step.project")}
                  testId="code-project"
                />
                <p>{t("shell.code.step.item")}</p>
                <CommandLine
                  command="tranibor code --item <KEY>"
                  what={t("shell.code.step.item")}
                  testId="code-item"
                />
              </li>
            </ol>
          </Card>
          <Card title={t("shell.code.mine")}>
            {!sessions.data ? (
              <ReadState lecture={sessions} quoi={t("shell.code.reading")} />
            ) : sessions.data.items.length === 0 ? (
              <Empty>{t("shell.code.none")}</Empty>
            ) : (
              <Table
                aria-label={t("shell.code.sessions")}
                data-testid="my-code-sessions"
              >
                <THead>
                  <TR>
                    <TH>{t("shell.code.col.status")}</TH>
                    <TH>{t("shell.code.col.project")}</TH>
                    <TH>{t("shell.code.col.item")}</TH>
                    <TH>{t("shell.code.col.tool")}</TH>
                    <TH>{t("shell.code.col.credential")}</TH>
                    <TH>{t("shell.code.col.duration")}</TH>
                    <TH align="right">{t("shell.code.col.spent")}</TH>
                  </TR>
                </THead>
                <TBody>
                  {sessions.data.items.map((session) => (
                    <TR
                      key={session.id}
                      data-testid="my-code-session"
                      data-session={session.id}
                    >
                      <TD>
                        <Badge tone={STATUS_TONE[session.status]}>
                          {t(`shell.code.status.${session.status}`)}
                        </Badge>
                      </TD>
                      <TD data-verbatim>{session.project}</TD>
                      <TD data-verbatim>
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
                      </TD>
                      <TD className="font-mono text-xs" data-verbatim>
                        {session.tool}
                      </TD>
                      <TD>
                        {t(`shell.activity.credential.${session.credential}`)}
                      </TD>
                      <TD>{lasted(session)}</TD>
                      <TD
                        align="right"
                        className="font-mono text-xs"
                        data-testid="my-code-session-spend"
                      >
                        {session.spent_usd == null
                          ? "—"
                          : usd(session.spent_usd)}
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

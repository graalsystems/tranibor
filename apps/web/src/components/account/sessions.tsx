// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Monitor, Smartphone, Tablet, Terminal } from "lucide-react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { DataTable, type DataColumn } from "@/components/data-table";
import { Badge, Card, ErrorNote, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { BrowserSession } from "@/lib/types";
import { browserLabel, describeBrowser } from "@/lib/user-agent";

type Translate = ReturnType<typeof useMessages>["t"];

const DEVICE_ICONS = {
  computer: Monitor,
  phone: Smartphone,
  tablet: Tablet,
} as const;

/** How a session was opened, in words. */
const CHANNELS: Record<string, MessageKey> = {
  oidc: "shell.sessions.channelOidc",
  device: "shell.sessions.channelDevice",
  saml: "shell.sessions.channelSaml",
  renewed: "shell.sessions.channelRenewed",
  pairing: "shell.sessions.channelPairing",
  passkey: "shell.sessions.channelPasskey",
  owner: "shell.sessions.channelOwner",
};

/**
 * Where the person is signed in (ADR 0130; OR-1204A-account-lists, ADR 0265): one row per session — where,
 * from which address, since when, last active, until when — searchable, sortable, in pages the server sends
 * (ADR 0206); the ticked sessions are ended together after a confirmation, and all the others at once from the
 * card's header. This browser's own session cannot be ticked into an ending: signing out does that. An ended session is refused at its next request,
 * wherever it is; a copy of its cookie opens nothing.
 */
export function SessionsCard({ className }: { className?: string }) {
  const queryClient = useQueryClient();
  const { t } = useMessages();
  // The server pages the list, most recently active first (ADR 0206); "More" asks for the next page.
  const sessions = useInfiniteQuery({
    queryKey: ["my-sessions", "list"],
    queryFn: ({ pageParam }) =>
      api.mySessions({ cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  // Whether this browser is listed, and whether others exist, are asked of the server: the loaded pages
  // may not hold them.
  const here = useQuery({
    queryKey: ["my-sessions", "current"],
    queryFn: () => api.mySessions({ current: true, limit: 1 }),
  });
  const others = useQuery({
    queryKey: ["my-sessions", "others"],
    queryFn: () => api.mySessions({ current: false, limit: 2 }),
  });
  const list = sessions.data?.pages.flatMap((page) => page.items) ?? [];
  const otherSessions = others.data?.items ?? [];
  const listed = (here.data?.items.length ?? 0) > 0;
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: ["my-sessions"] });

  const columns: DataColumn<BrowserSession>[] = [
    {
      key: "where",
      header: t("shell.sessions.col.where"),
      cell: (session) => <SessionLabel session={session} />,
      sortValue: (session) => sessionLabel(session, t),
    },
    {
      key: "ip",
      header: t("shell.sessions.col.ip"),
      cell: (session) => (
        <span className="font-mono text-xs" data-verbatim>
          {session.ip ?? "—"}
        </span>
      ),
      sortValue: (session) => session.ip,
    },
    {
      key: "signedIn",
      header: t("shell.sessions.col.signedIn"),
      cell: (session) => {
        const channel = CHANNELS[session.channel];
        return (
          <span className="text-xs">
            {t("shell.sessions.signedIn", {
              date: shortDate(session.created_at),
              channel: channel ? t(channel) : session.channel,
            })}
          </span>
        );
      },
      sortValue: (session) => session.created_at,
    },
    {
      key: "active",
      header: t("shell.sessions.col.active"),
      cell: (session) => (
        <span className="text-xs">
          {session.current
            ? t("shell.sessions.activeNow")
            : t("shell.sessions.active", {
                when: relative(session.last_seen_at ?? session.created_at),
              })}
        </span>
      ),
      sortValue: (session) => session.last_seen_at ?? session.created_at,
    },
    {
      key: "ends",
      header: t("shell.sessions.col.ends"),
      cell: (session) => {
        const surface = session.kind === "cli" || session.kind === "editor";
        return (
          <span className="text-xs">
            {t("shell.sessions.ends", { date: shortDate(session.expires_at) })}
            {surface && session.idle_expires_at && (
              <span className="block text-ink-muted">
                {t("shell.sessions.idleUntil", {
                  date: shortDate(session.idle_expires_at),
                })}
              </span>
            )}
          </span>
        );
      },
      sortValue: (session) => session.expires_at,
    },
  ];

  return (
    <Card
      title={t("shell.common.sessions")}
      id="sessions"
      className={className}
      action={
        otherSessions.length > 0 && (
          <ConfirmedGesture
            tonDuBouton="danger"
            question={t(
              otherSessions.length === 1
                ? "shell.sessions.signOutOthersQuestionOne"
                : "shell.sessions.signOutOthersQuestionMany",
            )}
            confirmer={t("shell.sessions.signOutOthersConfirm")}
            action={async () => {
              await api.endOtherSessions();
              await refresh();
            }}
          >
            {t("shell.sessions.signOutOthers")}
          </ConfirmedGesture>
        )
      }
    >
      <p className="mb-3 text-xs text-ink-muted">{t("shell.sessions.intro")}</p>
      {sessions.error ? (
        <ErrorNote>{String(sessions.error)}</ErrorNote>
      ) : !sessions.data ? (
        <ReadState lecture={sessions} quoi={t("shell.sessions.read")} />
      ) : (
        <DataTable
          rows={list}
          columns={columns}
          rowKey={(session) => session.id}
          searchText={(session) =>
            [
              sessionLabel(session, t),
              session.ip,
              session.user_agent,
              CHANNELS[session.channel]
                ? t(CHANNELS[session.channel]!)
                : session.channel,
            ]
              .filter(Boolean)
              .join(" ")
          }
          searchPlaceholder={t("shell.sessions.search")}
          bulkActions={[
            {
              key: "end",
              label: t("shell.sessions.end"),
              tone: "danger",
              // This browser's own session is ended by signing out, not from this list.
              disabled: (rows) => rows.some((session) => session.current),
              confirm: (rows) =>
                rows.length === 1
                  ? t("shell.sessions.endQuestion", {
                      label: sessionLabel(rows[0]!, t),
                    })
                  : t("shell.sessions.endManyQuestion", { n: rows.length }),
              confirmLabel: t("shell.sessions.endConfirm"),
              run: async (rows) => {
                try {
                  for (const session of rows) await api.endSession(session.id);
                } finally {
                  await refresh();
                }
              },
            },
          ]}
          caption={t("shell.sessions.yours")}
          more={{
            hasMore: Boolean(sessions.hasNextPage),
            loading: sessions.isFetchingNextPage,
            load: () => sessions.fetchNextPage(),
          }}
        />
      )}
      {sessions.isSuccess && here.isSuccess && !listed && (
        <p className="mt-3 text-xs text-ink-muted">
          {t("shell.sessions.notListed")}
        </p>
      )}
    </Card>
  );
}

/** A session in words: the browser it was opened in, or the command line or editor that holds it. */
function sessionLabel(session: BrowserSession, t: Translate): string {
  const surface = session.kind === "cli" || session.kind === "editor";
  if (surface) {
    const name =
      session.client_name ??
      (session.kind === "cli"
        ? t("shell.sessions.commandLine")
        : t("shell.sessions.editor"));
    return t(
      session.kind === "cli"
        ? "shell.sessions.surfaceCli"
        : "shell.sessions.surfaceEditor",
      { name },
    );
  }
  return session.user_agent
    ? browserLabel(session.user_agent)
    : t("shell.sessions.unknownBrowser");
}

function SessionLabel({ session }: { session: BrowserSession }) {
  const { t } = useMessages();
  const { device } = describeBrowser(session.user_agent);
  const surface = session.kind === "cli" || session.kind === "editor";
  const Icon = surface ? Terminal : DEVICE_ICONS[device];
  return (
    <span className="flex flex-wrap items-center gap-2" data-testid="session">
      <Icon
        aria-hidden
        className="size-4 shrink-0 text-ink-muted"
        strokeWidth={1.75}
      />
      <span title={session.user_agent ?? undefined}>
        {sessionLabel(session, t)}
      </span>
      {session.current && (
        <Badge tone="ok" variant="soft">
          {t("shell.sessions.thisSession")}
        </Badge>
      )}
    </span>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Monitor, Smartphone, Tablet, Terminal } from "lucide-react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Badge, Button, Card, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { BrowserSession } from "@/lib/types";
import { browserLabel, describeBrowser } from "@/lib/user-agent";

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
 * Where the person is signed in (ADR 0130): each browser session, the one this page is read in first,
 * and the gestures to end one, or all the others. An ended session is refused at its next request,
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
      <ul
        aria-label={t("shell.sessions.yours")}
        className="divide-y divide-line"
      >
        {list.map((session) => (
          <SessionRow key={session.id} session={session} onEnded={refresh} />
        ))}
      </ul>
      {sessions.hasNextPage && (
        <div className="mt-3">
          <Button
            size="sm"
            onClick={() => void sessions.fetchNextPage()}
            disabled={sessions.isFetchingNextPage}
          >
            {t("shell.common.more")}
          </Button>
        </div>
      )}
      {sessions.isSuccess && here.isSuccess && !listed && (
        <p className="mt-3 text-xs text-ink-muted">
          {t("shell.sessions.notListed")}
        </p>
      )}
      <ReadState lecture={sessions} quoi={t("shell.sessions.read")} />
    </Card>
  );
}

function SessionRow({
  session,
  onEnded,
}: {
  session: BrowserSession;
  onEnded: () => Promise<unknown>;
}) {
  const { t } = useMessages();
  const { device } = describeBrowser(session.user_agent);
  const surface = session.kind === "cli" || session.kind === "editor";
  const surfaceName =
    session.client_name ??
    (session.kind === "cli"
      ? t("shell.sessions.commandLine")
      : t("shell.sessions.editor"));
  const Icon = surface ? Terminal : DEVICE_ICONS[device];
  const label = surface
    ? t(
        session.kind === "cli"
          ? "shell.sessions.surfaceCli"
          : "shell.sessions.surfaceEditor",
        { name: surfaceName },
      )
    : session.user_agent
      ? browserLabel(session.user_agent)
      : t("shell.sessions.unknownBrowser");
  const channel = CHANNELS[session.channel];
  const facts = [
    session.ip,
    t("shell.sessions.signedIn", {
      date: shortDate(session.created_at),
      channel: channel ? t(channel) : session.channel,
    }),
    session.current
      ? t("shell.sessions.activeNow")
      : t("shell.sessions.active", {
          when: relative(session.last_seen_at ?? session.created_at),
        }),
    surface && session.idle_expires_at
      ? t("shell.sessions.idleUntil", {
          date: shortDate(session.idle_expires_at),
        })
      : "",
    t("shell.sessions.ends", { date: shortDate(session.expires_at) }),
  ].filter(Boolean);
  return (
    <li
      data-testid="session"
      className="flex items-start gap-3 py-2.5 first:pt-0 last:pb-0"
    >
      <Icon
        aria-hidden
        className="mt-0.5 size-4 shrink-0 text-ink-muted"
        strokeWidth={1.75}
      />
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2 text-sm text-ink">
          <span title={session.user_agent ?? undefined}>{label}</span>
          {session.current && (
            <Badge tone="ok" variant="soft">
              {t("shell.sessions.thisSession")}
            </Badge>
          )}
        </p>
        <p className="text-xs text-ink-muted">{facts.join(" · ")}</p>
      </div>
      {!session.current && (
        <ConfirmedGesture
          tonDuBouton="danger"
          question={t("shell.sessions.endQuestion", { label })}
          confirmer={t("shell.sessions.endConfirm")}
          action={async () => {
            await api.endSession(session.id);
            await onEnded();
          }}
        >
          {t("shell.sessions.end")}
        </ConfirmedGesture>
      )}
    </li>
  );
}

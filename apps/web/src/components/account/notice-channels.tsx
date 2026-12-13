// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Button, Card, ErrorNote, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { NoticeChannels } from "@/lib/types";

type Channel = NoticeChannels["channels"][number];

const LABELS: Record<Channel, MessageKey> = {
  web_push: "shell.noticeChannels.web_push",
  teams: "shell.noticeChannels.teams",
  slack: "shell.noticeChannels.slack",
  email: "shell.noticeChannels.email",
};

/**
 * Where I am told (S89-71, ADR 0246 §4): the order in which the platform tries my channels for a notice about
 * something that waits for me, among those my organisation's administrator offers (`/admin/notifications`). Each
 * change writes the whole order and the list shown is what the API answers.
 */
export function NoticeChannelsCard({ className }: { className?: string }) {
  const { t } = useMessages();
  const { org } = useSession();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const key = ["my-notice-channels", org];
  const order = useQuery({
    queryKey: key,
    queryFn: () => api.myNoticeChannels(org as string),
    retry: false,
    enabled: Boolean(org),
  });
  const current = order.data?.channels ?? [];

  async function write(channels: Channel[]) {
    setError(null);
    try {
      queryClient.setQueryData(key, await api.putMyNoticeChannels({ org: org as string, channels }));
    } catch (cause) {
      setError(cause instanceof Error && cause.message ? cause.message : t("shell.noticeChannels.failed"));
    }
  }

  const move = (at: number, by: -1 | 1) => {
    const next = [...current];
    next.splice(at + by, 0, ...next.splice(at, 1));
    void write(next);
  };
  const offered = order.data?.offered ?? [];
  const reach = (id: Channel) => offered.find((o) => o.channel === id)?.reach;

  return (
    <Card title={t("shell.noticeChannels.title")} id="notice-channels" className={className}>
      <p className="mb-3 text-xs text-ink-muted">{t("shell.noticeChannels.intro")}</p>
      {order.data && offered.length === 0 && (
        <p className="mb-3 text-xs text-ink" data-testid="notice-channels-not-offered">
          {t("shell.noticeChannels.notOffered")}
        </p>
      )}
      {order.data?.is_default && offered.length > 0 && (
        <p className="mb-3 text-xs text-ink" data-testid="notice-channels-default">
          {t("shell.noticeChannels.default")}
        </p>
      )}
      {order.data && offered.length > 0 && current.length === 0 && (
        <p className="mb-3 text-xs text-ink" data-testid="notice-channels-none">
          {t("shell.noticeChannels.none")}
        </p>
      )}
      <ol aria-label={t("shell.noticeChannels.title")} className="divide-y divide-line">
        {current.map((id, at) => (
          <li key={id} data-testid={`notice-channel-${id}`} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
            <span>
              {at + 1}. {t(LABELS[id])}
              {reach(id) === "link_account" && (
                <Link href="#linked-accounts" className="ml-2 text-xs underline">
                  {t("shell.noticeChannels.linkAccount")}
                </Link>
              )}
              {reach(id) === "no_device" && (
                <Link href="#notifications" className="ml-2 text-xs underline">
                  {t("shell.noticeChannels.noDevice")}
                </Link>
              )}
            </span>
            <span className="flex gap-2">
              <Button size="sm" disabled={at === 0} onClick={() => move(at, -1)}>
                {t("shell.noticeChannels.up")}
              </Button>
              <Button size="sm" disabled={at === current.length - 1} onClick={() => move(at, 1)}>
                {t("shell.noticeChannels.down")}
              </Button>
              <Button size="sm" onClick={() => void write(current.filter((c) => c !== id))}>
                {t("shell.noticeChannels.remove")}
              </Button>
            </span>
          </li>
        ))}
      </ol>
      {order.data && (
        <div className="mt-3 flex flex-wrap gap-2">
          {offered
            .filter((o) => !current.includes(o.channel))
            .map((o) => (
              <Button key={o.channel} size="sm" onClick={() => void write([...current, o.channel])}>
                {t("shell.noticeChannels.add", { channel: t(LABELS[o.channel]) })}
              </Button>
            ))}
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <ReadState lecture={order} quoi={t("shell.noticeChannels.read")} />
    </Card>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { NoticeChannels } from "@/lib/types";

type Channel = NoticeChannels["channels"][number];

/** The channels the platform offers, in the platform's default order (ADR 0246 §4). */
const CHANNELS: { id: Channel; label: MessageKey }[] = [
  { id: "web_push", label: "shell.noticeChannels.web_push" },
  { id: "slack", label: "shell.noticeChannels.slack" },
  { id: "email", label: "shell.noticeChannels.email" },
];

/**
 * Where I am told (S89-71, ADR 0246 §4): the order in which the platform tries my channels for a notice about
 * something that waits for me. Each change writes the whole order and the list shown is what the API answers.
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
  const label = (id: Channel) => CHANNELS.find((c) => c.id === id)?.label as MessageKey;

  return (
    <Card title={t("shell.noticeChannels.title")} id="notice-channels" className={className}>
      <p className="mb-3 text-xs text-ink-muted">{t("shell.noticeChannels.intro")}</p>
      {order.data?.is_default && (
        <p className="mb-3 text-xs text-ink" data-testid="notice-channels-default">
          {t("shell.noticeChannels.default")}
        </p>
      )}
      {order.data && current.length === 0 && (
        <p className="mb-3 text-xs text-ink" data-testid="notice-channels-none">
          {t("shell.noticeChannels.none")}
        </p>
      )}
      <ol aria-label={t("shell.noticeChannels.title")} className="divide-y divide-line">
        {current.map((id, at) => (
          <li key={id} data-testid={`notice-channel-${id}`} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
            <span>
              {at + 1}. {t(label(id))}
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
          {CHANNELS.filter((c) => !current.includes(c.id)).map((c) => (
            <Button key={c.id} size="sm" onClick={() => void write([...current, c.id])}>
              {t("shell.noticeChannels.add", { channel: t(c.label) })}
            </Button>
          ))}
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <ReadState lecture={order} quoi={t("shell.noticeChannels.read")} />
    </Card>
  );
}

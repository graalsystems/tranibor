// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, useSyncExternalStore } from "react";
import { Badge, Button, Card, ErrorNote, ReadState } from "@/components/ui";
import { api, IS_MOCK } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { disableNotifications, enableNotifications, pushSupport } from "@/lib/push";
import { browserLabel } from "@/lib/user-agent";

/**
 * Notifications (ADR 0194 §7): what waits for the person, told to this device. The service worker is registered, and
 * the permission asked, only when the person presses the button; nothing is installed by loading the page. A
 * notification names a kind and a place, never the content, and carries no decision: it opens the console.
 */
export function NotificationsCard({ className }: { className?: string }) {
  const { t } = useMessages();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  // What the browser can do is read in the browser only: the server render says "unsupported" and never differs.
  const support = useSyncExternalStore(
    () => () => undefined,
    pushSupport,
    (): ReturnType<typeof pushSupport> => "unsupported",
  );
  const devices = useQuery({
    queryKey: ["my-push-subscriptions"],
    queryFn: () => api.myPushSubscriptions(),
    retry: false,
    enabled: !IS_MOCK,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["my-push-subscriptions"] });
  const list = devices.data?.items ?? [];
  const here = list.find((device) => device.current);
  const name = browserLabel(typeof navigator === "undefined" ? "" : navigator.userAgent);

  async function turnOn() {
    setError(null);
    try {
      await enableNotifications(name);
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error && cause.message === "permission-denied"
          ? t("shell.notifications.denied")
          : t("shell.notifications.failed"),
      );
    }
  }

  return (
    <Card title={t("shell.notifications.title")} id="notifications" className={className}>
      <p className="mb-3 text-xs text-ink-muted">{t("shell.notifications.intro")}</p>
      {support === "needs-home-screen" && (
        <p className="mb-3 text-xs text-ink">{t("shell.notifications.homeScreen")}</p>
      )}
      {support === "unsupported" && <p className="mb-3 text-xs text-ink">{t("shell.notifications.unsupported")}</p>}
      <ul aria-label={t("shell.notifications.devices")} className="divide-y divide-line">
        {list.map((device) => (
          <li key={device.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
            <span className="min-w-0">
              <span data-verbatim>{device.device_name}</span>
              {device.current && <Badge tone="info">{t("shell.notifications.thisDevice")}</Badge>}
              <span className="block text-xs text-ink-muted" data-verbatim>
                {device.host}
                {device.last_success_at && ` · ${t("shell.notifications.lastSent")} ${relative(device.last_success_at)}`}
                {device.last_failure && ` · ${device.last_failure}`}
              </span>
            </span>
            <span className="flex gap-2">
              <Button size="sm" onClick={() => void api.testPushSubscription(device.id).then(refresh, () => undefined)}>
                {t("shell.notifications.test")}
              </Button>
              <Button
                size="sm"
                onClick={() => void (device.current ? disableNotifications(device.id) : api.deletePushSubscription(device.id)).then(refresh)}
              >
                {t("shell.notifications.remove")}
              </Button>
            </span>
          </li>
        ))}
      </ul>
      {support === "supported" && !here && (
        <div className="mt-3">
          <Button size="sm" onClick={() => void turnOn()}>
            {t("shell.notifications.turnOn")}
          </Button>
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      {!IS_MOCK && <ReadState lecture={devices} quoi={t("shell.notifications.read")} />}
    </Card>
  );
}

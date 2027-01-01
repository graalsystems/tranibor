// SPDX-License-Identifier: Apache-2.0
"use client";

/** What this phone does for the app (S112-54), shown by the phone application only. */
import { useEffect, useState } from "react";
import { publicAppApi } from "@/lib/apps/api";
import { useAppMessages } from "@/lib/apps/i18n";
import { olderThan, phone, type PhoneHello } from "@/lib/apps/native";
import { appPath } from "@/lib/apps/session";
import type { PhoneSettingsProps } from "./registry";
import { TOUCH_BUTTON } from "./shell/parts";

export function PhoneSettings(props: PhoneSettingsProps) {
  return phone() ? <Settings {...props} /> : null;
}

/** The version this server offers, when it offers one: the application downloads nothing by itself. */
function useOffered(org: string, app: string): string | null {
  const [offered, setOffered] = useState<string | null>(null);
  useEffect(() => {
    let wanted = true;
    publicAppApi.app(org, app).then(
      (read) => wanted && setOffered(read.phone?.version ?? null),
      () => {},
    );
    return () => {
      wanted = false;
    };
  }, [org, app]);
  return offered;
}

function Settings({ org, app }: PhoneSettingsProps) {
  const offered = useOffered(org, app.slug);
  const { t } = useAppMessages();
  const [hello, setHello] = useState<PhoneHello | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let wanted = true;
    phone()
      ?.hello()
      .then(
        (read) => wanted && setHello(read),
        () => wanted && setFailed(true),
      );
    return () => {
      wanted = false;
    };
  }, []);

  if (!hello && !failed) return null;

  const press = async (gesture: () => Promise<void>) => {
    setBusy(true);
    setFailed(false);
    await gesture().catch(() => setFailed(true));
    setBusy(false);
  };
  const notifications = hello?.notifications;

  return (
    <section className="raised flex min-w-0 flex-col gap-2 rounded-md border border-line p-4">
      <h2 className="text-lg text-ink">{t("appsPhone.title")}</h2>
      {hello && notifications && (
        <>
          <p>
            {notifications.permission !== "granted"
              ? t(notifications.permission === "denied" ? "appsPhone.notifyDenied" : "appsPhone.notifyOff")
              : notifications.push
                ? t("appsPhone.notifyPush")
                : t("appsPhone.notifyEvery", { minutes: notifications.every_minutes })}
          </p>
          {notifications.permission !== "granted" && (
            <p className="text-sm text-ink-muted">
              {t("appsPhone.delay", { minutes: notifications.every_minutes })}
            </p>
          )}
          {notifications.permission === "ask" && (
            <button
              type="button"
              disabled={busy}
              className={TOUCH_BUTTON("secondary")}
              onClick={() =>
                void press(async () => {
                  const answer = await phone()!.askPermission();
                  setHello({ ...hello, notifications: answer.notifications });
                })
              }
            >
              {t("appsPhone.turnOn")}
            </button>
          )}
          {notifications.permission === "denied" && (
            <button
              type="button"
              disabled={busy}
              className={TOUCH_BUTTON("secondary")}
              onClick={() => void press(() => phone()!.settings("notifications"))}
            >
              {t("appsPhone.openSettings")}
            </button>
          )}
          {hello.messages_and_calls ? (
            <button
              type="button"
              disabled={busy}
              className={TOUCH_BUTTON("secondary")}
              onClick={() => void press(() => phone()!.settings("messages"))}
            >
              {t("appsPhone.choose")}
            </button>
          ) : (
            <p className="text-sm text-ink-muted">{t("appsPhone.readsNothing")}</p>
          )}
        </>
      )}
      {hello && offered && olderThan(hello.version, offered) && (
        <>
          <p>{t("appsPhone.newer", { version: offered })}</p>
          <a href={appPath(org, app.slug, "phone")} className={TOUCH_BUTTON("secondary")}>
            {t("appsPhone.howToInstall")}
          </a>
        </>
      )}
      {failed && (
        <p role="alert" className="text-danger-text">
          {t("appsPhone.failed")}
        </p>
      )}
    </section>
  );
}

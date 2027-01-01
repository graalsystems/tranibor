// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The pages a person reaches before they have a session: the app as anyone may read it, in its language and
 * colour. A suspended, a removed and an unknown app are told apart by nobody, so neither here.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import type { PublicApp } from "@tranibor/contracts/api";
import { publicAppApi } from "@/lib/apps/api";
import { AppMessagesProvider, useAppMessages } from "@/lib/apps/i18n";
import { isNoNetwork } from "@/lib/apps/session";
import { useLook } from "./look";
import { Logo, Page, TITLE, TOUCH_BUTTON, Words } from "./parts";

type Found = { app: PublicApp } | { error: "unknown" | "offline" } | null;

export function usePublicApp(org: string, app: string) {
  const [found, setFound] = useState<Found>(null);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    let wanted = true;
    publicAppApi.app(org, app).then(
      (read) => wanted && setFound({ app: read }),
      (error: unknown) => wanted && setFound({ error: isNoNetwork(error) ? "offline" : "unknown" }),
    );
    return () => {
      wanted = false;
    };
  }, [org, app, again]);
  return { found, retry: useCallback(() => setAgain((n) => n + 1), []) };
}

function Missing({ offline, retry }: { offline: boolean; retry: () => void }) {
  const { t } = useAppMessages();
  return (
    <Page>
      <h1 className={TITLE}>{t(offline ? "appsShell.noNetworkYet" : "appsShell.unknownApp")}</h1>
      {offline && (
        <button type="button" className={TOUCH_BUTTON()} onClick={retry}>
          {t("appsShell.retry")}
        </button>
      )}
    </Page>
  );
}

export function Door({ org, app, children }: { org: string; app: string; children: (read: PublicApp) => ReactNode }) {
  const { found, retry } = usePublicApp(org, app);
  const read = found && "app" in found ? found.app : null;
  useLook(read?.look?.colour, read?.language);
  if (!found) return <Page>{null}</Page>;
  return (
    <AppMessagesProvider language={read?.language ?? "en"}>
      {read ? (
        <Page>
          <title>{read.name}</title>
          <Logo src={read.look?.logo} />
          <h1 className={TITLE}>
            <Words>{read.name}</Words>
          </h1>
          <p className="min-w-0 text-ink-muted">
            <Words>{read.customer}</Words>
          </p>
          {children(read)}
        </Page>
      ) : (
        <Missing offline={"error" in found && found.error === "offline"} retry={retry} />
      )}
    </AppMessagesProvider>
  );
}

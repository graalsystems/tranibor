// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * An invitation (S112-30). The token is after `#`: it is taken out of the address at once, kept in memory,
 * and sent only when the person presses "Open". A mail scanner that opens links uses nothing up.
 */
import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { PublicApp } from "@tranibor/contracts/api";
import { ApiError } from "@/lib/api";
import { publicAppApi } from "@/lib/apps/api";
import { useAppMessages, type AppMessageKey } from "@/lib/apps/i18n";
import { appPath, isNoNetwork } from "@/lib/apps/session";
import { browserLabel } from "@/lib/user-agent";
import { Door } from "./door";
import { TOUCH_BUTTON, Words } from "./parts";

export function Join({ org, app }: { org: string; app: string }) {
  // Above the door: the address is cleared before anything is fetched. Read while the first render is
  // made (nothing of it is drawn then), so the server, which never sees what follows `#`, agrees.
  const [token] = useState(() => (typeof window === "undefined" ? "" : window.location.hash.slice(1)));
  useEffect(() => {
    if (window.location.hash) window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }, []);
  return (
    <Door org={org} app={app}>
      {(read) => <Accept org={org} app={app} read={read} token={token} />}
    </Door>
  );
}

function Accept({ org, app, read, token }: { org: string; app: string; read: PublicApp; token: string }) {
  const { t } = useAppMessages();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<AppMessageKey | null>(null);
  const signIn = (
    <Link href={appPath(org, app, "sign-in")} className={TOUCH_BUTTON("secondary")}>
      {t("appsShell.signInWithAddress")}
    </Link>
  );
  if (!token)
    return (
      <>
        <p>{t("appsShell.noToken")}</p>
        {signIn}
      </>
    );

  const open = async () => {
    setBusy(true);
    setRefused(null);
    try {
      await publicAppApi.join(org, app, { token, client: "browser", device_name: browserLabel(navigator.userAgent).slice(0, 80) });
      router.replace(appPath(org, app));
    } catch (error) {
      setBusy(false);
      const status = error instanceof ApiError ? error.status : 0;
      setRefused(
        status === 422 || status === 404
          ? "appsShell.linkDead"
          : status === 429
            ? "appsShell.tooMany"
            : isNoNetwork(error)
              ? "appsShell.noNetworkYet"
              : "appsShell.failed",
      );
    }
  };

  return (
    <>
      <p>
        <Words>{t("appsShell.invitedBy", { partner: read.partner, customer: read.customer })}</Words>
      </p>
      {refused && (
        <p role="alert" className="text-danger-text">
          {t(refused)}
        </p>
      )}
      {refused === "appsShell.linkDead" ? (
        signIn
      ) : (
        <button type="button" className={TOUCH_BUTTON()} disabled={busy} onClick={open}>
          {t(busy ? "appsShell.opening" : "appsShell.open")}
        </button>
      )}
    </>
  );
}

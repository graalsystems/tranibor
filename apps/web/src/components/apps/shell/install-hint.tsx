// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * On an iPhone or an iPad, shown once: how to put the app on the home screen, which the browser offers
 * under "Share" only, and without which it sends no notification.
 */
import { useState } from "react";
import { useAppMessages } from "@/lib/apps/i18n";
import { useAppSession } from "@/lib/apps/session";
import { appStoredName } from "@/lib/stored-names";
import { TOUCH_BUTTON } from "./parts";

export function InstallHint() {
  const { org, app } = useAppSession();
  const { t } = useAppMessages();
  // Drawn only in a browser, once the app was read: what the browser says can be read at once.
  const [shown, setShown] = useState(() => {
    const iphone = /iPad|iPhone|iPod/.test(navigator.userAgent);
    const installed =
      (navigator as Navigator & { standalone?: boolean }).standalone === true ||
      window.matchMedia?.("(display-mode: standalone)").matches;
    try {
      return iphone && !installed && !window.localStorage.getItem(appStoredName(org, app, "install-hint"));
    } catch {
      // A browser that stores nothing would show it at every page: it is not shown.
      return false;
    }
  });
  if (!shown) return null;
  return (
    <aside aria-label={t("appsShell.installTitle")} className="raised flex flex-wrap gap-4 rounded-md border border-line p-4">
      {/* The share button as iOS draws it, then the line to choose. */}
      <svg aria-hidden viewBox="0 0 48 64" className="h-16 w-12 shrink-0 text-ink" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
        <path d="M16 18H10v24h28V18h-6M24 30V4M16 12l8-8 8 8" />
        <rect x="8" y="50" width="32" height="12" rx="4" />
        <path d="M24 52v8M20 56h8" />
      </svg>
      {/* Under the drawing when the text is large, beside it otherwise. */}
      <div className="flex min-w-0 flex-1 basis-48 flex-col gap-2">
        <p className="font-semibold text-ink">{t("appsShell.installTitle")}</p>
        <p>{t("appsShell.installShare")}</p>
        <p>{t("appsShell.installAdd")}</p>
        <button
          type="button"
          className={TOUCH_BUTTON("secondary", "self-start")}
          onClick={() => {
            window.localStorage.setItem(appStoredName(org, app, "install-hint"), "seen");
            setShown(false);
          }}
        >
          {t("appsShell.installDone")}
        </button>
      </div>
    </aside>
  );
}

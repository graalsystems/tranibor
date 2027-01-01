// SPDX-License-Identifier: Apache-2.0
"use client";

import { AppMessagesProvider, useAppMessages } from "@/lib/apps/i18n";
import { Page, TITLE, TOUCH_BUTTON } from "@/components/apps/shell/parts";

function Said({ retry }: { retry: () => void }) {
  const { t } = useAppMessages();
  return (
    <Page>
      <h1 className={TITLE}>{t("appsShell.failed")}</h1>
      <button type="button" className={TOUCH_BUTTON()} onClick={retry}>
        {t("appsShell.retry")}
      </button>
    </Page>
  );
}

/** A page that failed to draw, in the language the page was in. */
export default function AppError({ reset }: { reset: () => void }) {
  const language = typeof document !== "undefined" && document.documentElement.lang === "fr" ? "fr" : "en";
  return (
    <AppMessagesProvider language={language}>
      <Said retry={reset} />
    </AppMessagesProvider>
  );
}

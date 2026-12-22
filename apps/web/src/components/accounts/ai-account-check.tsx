// SPDX-License-Identifier: Apache-2.0
"use client";

import { InfoTip } from "@/components/info-tip";
import { Button } from "@/components/ui";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { LentSubscriptionCheck } from "@/lib/types";

/**
 * Whether an AI account of mine still answers (ADR 0306): a button, and how the last check ended. A refusal or a
 * limit is said above, as a run's is. A check spends a little of the plan, which the (i) next to the button says
 * before it is used.
 */
export function AiAccountCheck({
  subscription,
  check,
  busy,
  onCheck,
}: {
  subscription: string;
  check: LentSubscriptionCheck | null;
  busy: boolean;
  onCheck: () => void;
}) {
  const { t } = useMessages();
  const running = check?.state === "running";
  return (
    <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
      <Button size="sm" disabled={busy || running} onClick={onCheck}>
        {t("shell.aiAccounts.check.do")}
      </Button>
      <InfoTip label={t("shell.infoTip.about", { title: t("shell.aiAccounts.check.do") })}>
        {t("shell.aiAccounts.check.help", { subscription })}
      </InfoTip>
      <p role="status" className="max-w-md text-xs text-ink-muted">
        {running
          ? t("shell.aiAccounts.check.running", { subscription })
          : check?.state === "ok"
            ? t("shell.aiAccounts.check.ok", { subscription, when: shortDate(check.at) })
            : check?.state === "failed"
              ? t("shell.aiAccounts.check.failed")
              : null}
      </p>
    </div>
  );
}

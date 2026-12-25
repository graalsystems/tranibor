// SPDX-License-Identifier: Apache-2.0
"use client";

import type { AutomationDelegation } from "@tranibor/contracts/api";
import { Button } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/** The reminder's delay by default (`assistant_delegations.REMIND_DAYS`); an installation's own shows through
 *  `reminded_at`, set once the owner was told. */
const ENDS_SOON_MS = 7 * 24 * 3600 * 1000;

export function endsSoon(shown: AutomationDelegation, now: number = Date.now()): boolean {
  return Boolean(shown.delegation?.reminded_at) || (Boolean(shown.expires_at) && Date.parse(shown.expires_at as string) - now <= ENDS_SOON_MS);
}

/**
 * The renewal of an agreement that still holds (S108-06, ADR 0356 §8): the same gesture as agreeing, with the reads
 * the server shows; the new agreement replaces this one and the schedule stays as it is. Always there, and put forward
 * when the agreement ends soon.
 */
export function RenewAgreement({ shown, pending, onRenew }: { shown: AutomationDelegation; pending: boolean; onRenew: () => void }) {
  const { t } = useMessages();
  const soon = endsSoon(shown);
  return (
    <>
      {soon && <p className="basis-full text-xs text-ink">{t("shell.automation.delegation.endsSoon")}</p>}
      <Button size="sm" tone={soon ? "accent" : undefined} disabled={pending} onClick={onRenew}>
        {t("shell.automation.delegation.renew")}
      </Button>
    </>
  );
}

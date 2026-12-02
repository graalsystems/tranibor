// SPDX-License-Identifier: Apache-2.0
"use client";

import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Badge } from "@/components/ui";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { LinkedAccount } from "@/lib/types";
import { instanceLabel } from "./forge";

/**
 * A list of linked forge accounts (ADR 0161): the forge, the login and its profile, and whether the member
 * proved it (Verified) or an administrator declared it (Declared). The console draws the avatar from the
 * login: it loads no image from a forge. Reused by My account, the members' administration and, later, a
 * member's profile.
 */
export function LinkedAccountList({
  accounts,
  onRemove,
  showOrg = false,
  label,
}: {
  accounts: LinkedAccount[];
  /** Offered when given: removes the link after a confirmation. */
  onRemove?: (account: LinkedAccount) => Promise<unknown>;
  showOrg?: boolean;
  label?: string;
}) {
  const { t } = useMessages();
  if (accounts.length === 0) return null;
  return (
    <ul
      aria-label={label ?? t("admin.accounts.title")}
      className="divide-y divide-line"
    >
      {accounts.map((account) => (
        <LinkedAccountRow
          key={account.id}
          account={account}
          onRemove={onRemove}
          showOrg={showOrg}
        />
      ))}
    </ul>
  );
}

function LinkedAccountRow({
  account,
  onRemove,
  showOrg,
}: {
  account: LinkedAccount;
  onRemove?: (account: LinkedAccount) => Promise<unknown>;
  showOrg: boolean;
}) {
  const { t } = useMessages();
  const forge = instanceLabel(account.provider, account.base_url);
  const facts = [
    showOrg ? account.org : null,
    t("admin.accounts.externalId", { id: account.external_id }),
    account.verified && account.verified_at
      ? t("admin.accounts.verifiedOn", { date: shortDate(account.verified_at) })
      : account.created_by
        ? t("admin.accounts.declaredBy", { who: account.created_by })
        : t("admin.accounts.declaredFact"),
  ].filter(Boolean);
  return (
    <li
      data-testid={`linked-${account.provider}-${account.external_id}`}
      className="flex items-center gap-3 py-2.5 first:pt-0 last:pb-0"
    >
      <span
        aria-hidden
        className="flex size-8 shrink-0 items-center justify-center rounded-full border border-line bg-surface-muted text-xs font-medium text-ink"
      >
        {account.login.slice(0, 1).toUpperCase()}
      </span>
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2 text-sm text-ink">
          <span className="text-ink-muted">{forge}</span>
          {account.profile_url ? (
            <a
              href={account.profile_url}
              target="_blank"
              rel="noreferrer"
              className="font-medium"
              data-verbatim
            >
              {account.login}
            </a>
          ) : (
            <span className="font-medium" data-verbatim>
              {account.login}
            </span>
          )}
          {account.verified ? (
            <Badge
              tone="ok"
              variant="soft"
              title={t("admin.accounts.verifiedTitle")}
            >
              {t("admin.accounts.verified")}
            </Badge>
          ) : (
            <Badge
              tone="warn"
              variant="soft"
              title={t("admin.accounts.declaredTitle")}
            >
              {t("admin.accounts.declared")}
            </Badge>
          )}
        </p>
        <p className="text-xs text-ink-muted">{facts.join(" · ")}</p>
      </div>
      {onRemove && (
        <ConfirmedGesture
          tonDuBouton="danger"
          question={t("admin.accounts.unlinkQuestion", {
            login: account.login,
            forge,
          })}
          confirmer={t("admin.accounts.unlink")}
          action={async () => {
            await onRemove(account);
          }}
        >
          {t("admin.accounts.unlink")}
        </ConfirmedGesture>
      )}
    </li>
  );
}

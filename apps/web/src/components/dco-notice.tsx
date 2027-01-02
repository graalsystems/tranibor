// SPDX-License-Identifier: Apache-2.0
/** What approving a merge certifies (ADR TRANIBOR-3): the DCO, under the identity the person declared. */
"use client";

import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";

/**
 * Shown before the click, only on a request that guards a merge on a repository that signs its merges off
 * (`certifies_merge`). The identity is the declared Git identity, never the account's e-mail address. Without
 * one it says so, links to the profile, and reports `blocked` so the caller disables approving.
 */
export function DcoNotice({ onBlocked }: { onBlocked?: (blocked: boolean) => void }) {
  const { t } = useMessages();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api.me(), retry: false });
  const name = me.data?.git_name?.trim();
  const email = me.data?.git_email?.trim();
  const declared = Boolean(name && email);
  const blocked = me.isSuccess ? !declared : true;
  useEffect(() => {
    onBlocked?.(blocked);
  }, [blocked, onBlocked]);
  if (!me.isSuccess) return null;
  if (declared) {
    return (
      <p className="w-full text-sm" data-testid="dco-notice">
        {t("shell.dco.certifies", { identity: `${name} <${email}>` })}
      </p>
    );
  }
  return (
    <p className="w-full text-sm text-ink-muted" data-testid="dco-missing">
      {t("shell.dco.missing")}{" "}
      <a className="underline" href="/me/git-identity">
        {t("shell.dco.declare")}
      </a>
    </p>
  );
}

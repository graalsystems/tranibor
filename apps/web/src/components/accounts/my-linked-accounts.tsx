// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Alert, Button, Card, ErrorNote, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { ForgeInstance } from "@/lib/types";
import {
  CHAT_LABELS,
  instanceLabel,
  LINK_ERRORS,
  PROVIDER_LABELS,
} from "./forge";
import { LinkedAccountList } from "./linked-account-list";

/** Where the browser goes: a seam the tests replace. */
export const navigation = {
  assign: (url: string) => window.location.assign(url),
};

/** What the callback said, from `?linked=` or `?link_error=` (ADR 0161). */
function outcomeOf(
  search: string,
  t: (key: MessageKey, values?: Record<string, string | number>) => string,
): { ok: boolean; text: string } | null {
  const params = new URLSearchParams(search);
  const linked = params.get("linked");
  if (linked)
    return {
      ok: true,
      text: t("admin.accounts.linked", {
        provider:
          PROVIDER_LABELS[linked as keyof typeof PROVIDER_LABELS] ??
          CHAT_LABELS[linked as keyof typeof CHAT_LABELS] ??
          linked,
      }),
    };
  const error = params.get("link_error");
  if (error) {
    const known = LINK_ERRORS[error];
    return {
      ok: false,
      text: known ? t(known) : t("admin.accounts.notLinked"),
    };
  }
  return null;
}

/**
 * My accounts on code forges (ADR 0161): each one I proved by signing in to the forge, or an administrator
 * declared; a Link button per forge my organisations configured. The forge sends the browser back to the
 * API, which comes back here with the outcome.
 */
export function MyLinkedAccountsCard({
  className,
  search,
}: {
  className?: string;
  search?: string;
}) {
  const queryClient = useQueryClient();
  const { t } = useMessages();
  const mine = useQuery({
    queryKey: ["my-linked-accounts"],
    queryFn: () => api.myLinkedAccounts(),
  });
  const [error, setError] = useState<string | null>(null);
  const [outcome] = useState(() =>
    outcomeOf(
      search ?? (typeof window === "undefined" ? "" : window.location.search),
      t,
    ),
  );
  const items = mine.data?.items ?? [];
  const instances = mine.data?.instances ?? [];
  const multiOrg = new Set(instances.map((i) => i.org)).size > 1;

  async function link(instance: ForgeInstance) {
    setError(null);
    try {
      const started = await api.startMyLinkedAccount(
        instance.provider,
        instance.org,
        instance.instance,
      );
      navigation.assign(started.authorization_url);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("admin.accounts.linkCouldNotStart"),
      );
    }
  }

  return (
    <Card
      title={t("admin.accounts.title")}
      info={t("admin.accounts.myIntro")}
      id="linked-accounts"
      className={className}
    >
      {outcome && (
        <div className="mb-3">
          <Alert tone={outcome.ok ? "ok" : "warn"}>{outcome.text}</Alert>
        </div>
      )}
      <LinkedAccountList
        accounts={items}
        showOrg={multiOrg}
        label={t("admin.accounts.yours")}
        onRemove={async (account) => {
          await api.deleteMyLinkedAccount(account.id);
          await queryClient.invalidateQueries({
            queryKey: ["my-linked-accounts"],
          });
        }}
      />
      {mine.isSuccess && items.length === 0 && (
        <p className="text-sm text-ink-muted">{t("admin.accounts.noneYet")}</p>
      )}
      {instances.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-2">
          {instances.map((instance) => {
            const label = instanceLabel(instance.provider, instance.base_url);
            return (
              <Button
                key={`${instance.org}/${instance.instance}`}
                size="sm"
                onClick={() => void link(instance)}
              >
                {multiOrg
                  ? t("admin.accounts.linkInOrg", {
                      forge: label,
                      org: instance.org,
                    })
                  : t("admin.accounts.link", { forge: label })}
              </Button>
            );
          })}
        </div>
      )}
      {mine.isSuccess && instances.length === 0 && (
        <p className="mt-3 text-xs text-ink-muted">
          {t("admin.accounts.noForge")}
        </p>
      )}
      <p className="mt-3 text-xs text-ink-muted">
        {t("admin.accounts.toolsElsewhere")}{" "}
        <Link href="/me/connected-accounts">
          {t("shell.connectedAccounts.title")}
        </Link>
      </p>
      {error && <ErrorNote>{error}</ErrorNote>}
      <ReadState lecture={mine} quoi={t("admin.accounts.readingYours")} />
    </Card>
  );
}

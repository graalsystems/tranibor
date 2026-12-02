// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, ErrorNote, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  DEFAULT_INSTANCES,
  PROVIDER_LABELS,
  type ForgeProvider,
} from "./forge";
import { LinkedAccountList } from "./linked-account-list";

const PROVIDERS = Object.keys(PROVIDER_LABELS) as ForgeProvider[];
const EMPTY = {
  other: false,
  provider: "github" as ForgeProvider,
  baseUrl: "",
  login: "",
};

/**
 * A member's linked forge accounts, as an organisation administrator manages them (ADR 0161): the list with
 * its Verified and Declared badges, and the form that declares one by login — stored NOT verified. The
 * platform reads the numeric id from the forge (ADR 0245): GitHub at github.com unless "Another instance"
 * names another forge or instance.
 * `readOnly`: the list alone, for the member reading their own profile (they link from My account).
 */
export function MemberLinkedAccounts({
  org,
  userId,
  readOnly = false,
}: {
  org: string;
  userId: string;
  readOnly?: boolean;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const key = ["member-linked-accounts", org, userId];
  const accounts = useInfiniteQuery({
    queryKey: key,
    queryFn: ({ pageParam }) =>
      api.memberLinkedAccounts(org, userId, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const rows = accounts.data?.pages.flatMap((page) => page.items) ?? [];
  const [draft, setDraft] = useState(EMPTY);
  const [error, setError] = useState<string | null>(null);
  // Without "Another instance", GitHub at github.com: the API's defaults, so nothing else is sent.
  const provider: ForgeProvider = draft.other ? draft.provider : "github";
  const baseUrl = draft.other ? draft.baseUrl.trim() : "";
  const needsInstance = !DEFAULT_INSTANCES[provider];

  async function act(gesture: () => Promise<unknown>, reset = false) {
    setError(null);
    try {
      await gesture();
      if (reset) setDraft(EMPTY);
      await client.invalidateQueries({ queryKey: key });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("admin.ask.refused"));
    }
  }

  const declare = () =>
    act(
      () =>
        api.declareMemberLinkedAccount(org, userId, {
          provider,
          base_url: baseUrl || null,
          login: draft.login.trim(),
        }),
      true,
    );

  return (
    <div className="space-y-2 text-sm">
      <LinkedAccountList
        accounts={rows}
        label={t("admin.accounts.ofMember")}
        onRemove={
          readOnly
            ? undefined
            : (account) =>
                act(() =>
                  api.deleteMemberLinkedAccount(org, userId, account.id),
                )
        }
      />
      {accounts.isSuccess && rows.length === 0 && (
        <p className="text-xs text-ink-muted">{t("admin.accounts.none")}</p>
      )}
      {accounts.hasNextPage && (
        <Button
          size="sm"
          onClick={() => void accounts.fetchNextPage()}
          disabled={accounts.isFetchingNextPage}
        >
          {t("admin.accounts.more")}
        </Button>
      )}
      {!readOnly && (
        <>
          <div className="flex flex-wrap items-end gap-2">
            <label className="flex min-w-0 flex-col gap-1">
              <span className="text-xs text-ink-muted">
                {t("admin.accounts.login")}
              </span>
              <Input
                value={draft.login}
                placeholder="octocat"
                onChange={(event) =>
                  setDraft({ ...draft, login: event.target.value })
                }
                className="w-auto"
              />
            </label>
            {draft.other && (
              <>
                <label className="flex min-w-0 flex-col gap-1">
                  <span className="text-xs text-ink-muted">
                    {t("admin.accounts.forge")}
                  </span>
                  <Select
                    value={draft.provider}
                    onChange={(event) =>
                      setDraft({
                        ...draft,
                        provider: event.target.value as ForgeProvider,
                      })
                    }
                    className="w-auto"
                  >
                    {PROVIDERS.map((option) => (
                      <option key={option} value={option}>
                        {PROVIDER_LABELS[option]}
                      </option>
                    ))}
                  </Select>
                </label>
                <label className="flex min-w-0 flex-col gap-1">
                  <span className="text-xs text-ink-muted">
                    {t("admin.accounts.instance")}
                  </span>
                  <Input
                    value={draft.baseUrl}
                    placeholder={
                      DEFAULT_INSTANCES[draft.provider] ??
                      "https://forge.example"
                    }
                    onChange={(event) =>
                      setDraft({ ...draft, baseUrl: event.target.value })
                    }
                    className="w-auto"
                  />
                </label>
              </>
            )}
            <Button
              size="sm"
              tone="primary"
              disabled={!draft.login.trim() || (needsInstance && !baseUrl)}
              onClick={() => void declare()}
            >
              {t("admin.accounts.declare")}
            </Button>
          </div>
          <label className="flex items-center gap-2 text-xs text-ink-muted">
            <input
              type="checkbox"
              checked={draft.other}
              onChange={(event) =>
                setDraft({ ...draft, other: event.target.checked })
              }
            />
            {t("admin.accounts.anotherInstance")}
          </label>
          <p className="text-xs text-ink-muted">
            {t("admin.accounts.declareNote")}
          </p>
        </>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

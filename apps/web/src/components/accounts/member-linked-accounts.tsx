// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { egressFlag, useEgressGuard } from "@/components/egress/egress-provider";
import { Button, ErrorNote, Input, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { EgressCancelled } from "@/lib/egress";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  DEFAULT_INSTANCES,
  PROVIDER_LABELS,
  type ForgeProvider,
} from "./forge";
import { LinkedAccountList } from "./linked-account-list";

const PROVIDERS = Object.keys(PROVIDER_LABELS) as ForgeProvider[];

/**
 * What a linked account is for, said where it is managed (OR-1204-17): which forges, what the platform
 * does with the link today, and why a declaration may not reach a forge that hides its profiles.
 */
export function LinkedAccountsPurpose() {
  const { t } = useMessages();
  return (
    <div
      className="mb-3 space-y-1 text-xs text-ink-muted"
      data-testid="linked-accounts-purpose"
    >
      <p>{t("admin.accounts.purpose")}</p>
      <p>{t("admin.accounts.providers")}</p>
      <p>{t("admin.accounts.privateForges")}</p>
    </div>
  );
}
const EMPTY = {
  other: false,
  provider: "github" as ForgeProvider,
  baseUrl: "",
  login: "",
  userId: "",
};

/** The forge's numeric user id, as the API takes it (`external_id`). */
const USER_ID = /^[0-9]{1,20}$/;

/** Where an administrator finds a member's numeric user id, per forge (#2709). */
const USER_ID_WHERE: Record<ForgeProvider, MessageKey> = {
  github: "admin.accounts.userIdWhere.github",
  gitlab: "admin.accounts.userIdWhere.gitlab",
  forgejo: "admin.accounts.userIdWhere.forgejo",
};

/**
 * The refusal of a declaration by login the forge would not answer (#2709), in the reader's language: a
 * forge that hides its profiles, one behind an authenticating proxy, a lookup token that cannot be read.
 * Null for any other error, which is shown as the API wrote it.
 */
export function forgeRefusal(
  cause: unknown,
  t: (key: MessageKey, values?: Record<string, string>) => string,
): string | null {
  if (!(cause instanceof ApiError)) return null;
  const { code, base_url: instance = "", connector } = cause.problem;
  if (code === "forge_private") {
    return connector
      ? t("admin.accounts.refused.privateToken", { instance, connector })
      : t("admin.accounts.refused.private", { instance });
  }
  if (code === "forge_behind_proxy") {
    return t("admin.accounts.refused.proxy", { instance });
  }
  if (code === "forge_lookup_token_unusable") {
    return t("admin.accounts.refused.tokenUnusable", {
      connector: connector ?? "",
    });
  }
  return null;
}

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
  const guard = useEgressGuard();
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
  // The numeric user id is offered under "Another instance" only: an instance that hides its profiles from
  // the platform is declared by id, and the forge is not asked (#2709). github.com profiles are public.
  const forgeUserId = draft.other ? draft.userId.trim() : "";
  const badUserId = forgeUserId !== "" && !USER_ID.test(forgeUserId);

  async function act(gesture: () => Promise<unknown>, reset = false) {
    setError(null);
    try {
      await gesture();
      if (reset) setDraft(EMPTY);
      await client.invalidateQueries({ queryKey: key });
    } catch (cause) {
      // Closing the network modal without choosing is not a failure to report.
      if (cause instanceof EgressCancelled) return;
      setError(
        forgeRefusal(cause, t) ??
          (cause instanceof Error ? cause.message : t("admin.ask.refused")),
      );
    }
  }

  // The forge's profile is read under the organisation's egress allowlist: a host not open yet opens the
  // network modal — "open it and retry" for an administrator, who to ask for anyone else (OR-1204-17).
  const declare = () =>
    act(
      () =>
        guard(
          (allow) =>
            api.declareMemberLinkedAccount(org, userId, {
              provider,
              base_url: baseUrl || null,
              login: draft.login.trim(),
              ...(forgeUserId ? { external_id: forgeUserId } : {}),
              ...egressFlag(allow),
            }),
          {
            gesture: t("admin.accounts.declareGesture", {
              login: draft.login.trim(),
            }),
            origin: `forge-lookup:${baseUrl || DEFAULT_INSTANCES[provider] || ""}`,
            reason: t("admin.accounts.declareReason", {
              login: draft.login.trim(),
            }),
          },
        ),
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
                <label className="flex min-w-0 flex-col gap-1">
                  <span className="text-xs text-ink-muted">
                    {t("admin.accounts.userId")}
                  </span>
                  <Input
                    value={draft.userId}
                    inputMode="numeric"
                    placeholder="583231"
                    aria-invalid={badUserId || undefined}
                    onChange={(event) =>
                      setDraft({ ...draft, userId: event.target.value })
                    }
                    className="w-32"
                  />
                </label>
              </>
            )}
            <Button
              size="sm"
              tone="primary"
              disabled={
                !draft.login.trim() || (needsInstance && !baseUrl) || badUserId
              }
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
          {draft.other && (
            <p
              className="text-xs text-ink-muted"
              data-testid="linked-accounts-user-id-where"
            >
              {t("admin.accounts.userIdHint")}{" "}
              {t(USER_ID_WHERE[provider], {
                instance: baseUrl || DEFAULT_INSTANCES[provider] || "https://forge.example",
              })}
            </p>
          )}
          {badUserId && <ErrorNote>{t("admin.accounts.userIdInvalid")}</ErrorNote>}
          <p className="text-xs text-ink-muted">
            {t("admin.accounts.declareNote")}
          </p>
        </>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

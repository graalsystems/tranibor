// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { DocsLink } from "@/components/docs-link";
import {
  egressFlag,
  useEgressGuard,
} from "@/components/egress/egress-provider";
import { Button, ErrorNote, Input, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { EgressCancelled } from "@/lib/egress";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { DEFAULT_INSTANCES, type ForgeProvider } from "./forge";
import { LinkedAccountList } from "./linked-account-list";

/**
 * Where the account lives, as one choice: the two public forges, whose address is known, and the
 * self-hosted ones, whose address is typed.
 */
const FORGES = {
  "github.com": { provider: "github", selfHosted: false },
  "gitlab.com": { provider: "gitlab", selfHosted: false },
  "github-enterprise": { provider: "github", selfHosted: true },
  "gitlab-self-managed": { provider: "gitlab", selfHosted: true },
  forgejo: { provider: "forgejo", selfHosted: true },
} as const satisfies Record<
  string,
  { provider: ForgeProvider; selfHosted: boolean }
>;
type Forge = keyof typeof FORGES;

/** Product names, the same in every language, but for the one that needs a word. */
const FORGE_LABELS: Record<Exclude<Forge, "gitlab-self-managed">, string> = {
  "github.com": "github.com",
  "gitlab.com": "gitlab.com",
  "github-enterprise": "GitHub Enterprise Server",
  forgejo: "Forgejo",
};

/** What a self-hosted forge's address looks like, until one is typed. */
const EXAMPLE_INSTANCE = "https://forge.example";

const EMPTY = {
  forge: "github.com" as Forge,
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
 * its Verified and Declared badges, and a button that opens the form declaring one by login — stored NOT
 * verified. What a link is for, and the forges that hide their profiles, are explained in the documentation
 * the form links to, and in the refusals themselves (OR-1222-member-page).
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
  const [declaring, setDeclaring] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const opener = useRef<HTMLSpanElement>(null);
  // Closing the form gives the focus back to the button that opened it.
  const restoreFocus = useRef(false);
  useEffect(() => {
    if (declaring || !restoreFocus.current) return;
    restoreFocus.current = false;
    opener.current?.querySelector("button")?.focus();
  }, [declaring]);

  const refresh = () => client.invalidateQueries({ queryKey: key });
  function close() {
    restoreFocus.current = true;
    setDeclaring(false);
  }

  async function remove(id: string) {
    setError(null);
    try {
      await api.deleteMemberLinkedAccount(org, userId, id);
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("admin.ask.refused"));
    }
  }

  return (
    <div className="space-y-3 text-sm">
      <LinkedAccountList
        accounts={rows}
        label={t("admin.accounts.ofMember")}
        onRemove={readOnly ? undefined : (account) => remove(account.id)}
      />
      {accounts.hasNextPage && (
        <Button
          size="sm"
          onClick={() => void accounts.fetchNextPage()}
          disabled={accounts.isFetchingNextPage}
        >
          {t("admin.accounts.more")}
        </Button>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2 empty:hidden">
        {accounts.isSuccess && rows.length === 0 && (
          <span className="text-ink-muted">{t("admin.accounts.none")}</span>
        )}
        {!readOnly && !declaring && (
          <span ref={opener} className="inline-flex">
            <Button size="sm" onClick={() => setDeclaring(true)}>
              {t("admin.accounts.declareAnAccount")}
            </Button>
          </span>
        )}
      </div>
      {accounts.error && <ErrorNote>{accounts.error.message}</ErrorNote>}
      {declaring && (
        <DeclareForm
          org={org}
          userId={userId}
          onDeclared={async () => {
            close();
            await refresh();
          }}
          onCancel={close}
        />
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

function DeclareForm({
  org,
  userId,
  onDeclared,
  onCancel,
}: {
  org: string;
  userId: string;
  onDeclared: () => Promise<unknown>;
  onCancel: () => void;
}) {
  const { t } = useMessages();
  const guard = useEgressGuard();
  const form = useRef<HTMLFormElement>(null);
  const [draft, setDraft] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lookupRefused, setLookupRefused] = useState(false);
  const { provider, selfHosted } = FORGES[draft.forge];
  const login = draft.login.trim();
  // A public forge's address is the API's default, so nothing is sent for it.
  const baseUrl = selfHosted ? draft.baseUrl.trim() : "";
  const instance = selfHosted
    ? baseUrl || EXAMPLE_INSTANCE
    : (DEFAULT_INSTANCES[provider] ?? "");
  // The numeric user id is asked where a lookup may not answer: an instance that may hide its profiles
  // (#2709), or any forge that has just refused one.
  const asksUserId = selfHosted || lookupRefused;
  const forgeUserId = asksUserId ? draft.userId.trim() : "";
  const badUserId = forgeUserId !== "" && !USER_ID.test(forgeUserId);
  const blocked = busy || !login || (selfHosted && !baseUrl) || badUserId;

  useEffect(() => {
    form.current?.querySelector<HTMLElement>("select, input")?.focus();
  }, []);

  // The forge's profile is read under the organisation's egress allowlist: a host not open yet opens the
  // network modal — "open it and retry" for an administrator, who to ask for anyone else (OR-1204-17).
  async function declare() {
    setError(null);
    setBusy(true);
    try {
      await guard(
        (allow) =>
          api.declareMemberLinkedAccount(org, userId, {
            provider,
            base_url: baseUrl || null,
            login,
            ...(forgeUserId ? { external_id: forgeUserId } : {}),
            ...egressFlag(allow),
          }),
        {
          gesture: t("admin.accounts.declareGesture", { login }),
          origin: `forge-lookup:${instance}`,
          reason: t("admin.accounts.declareReason", { login }),
        },
      );
      await onDeclared();
    } catch (cause) {
      // Closing the network modal without choosing is not a failure to report.
      if (!(cause instanceof EgressCancelled)) {
        if (cause instanceof ApiError && cause.status === 422)
          setLookupRefused(true);
        setError(
          forgeRefusal(cause, t) ??
            (cause instanceof Error ? cause.message : t("admin.ask.refused")),
        );
      }
      setBusy(false);
    }
  }

  return (
    <form
      ref={form}
      aria-label={t("admin.accounts.declareAnAccount")}
      data-testid="declare-account"
      className="space-y-3 rounded-md border border-line bg-surface-muted p-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!blocked) void declare();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("admin.accounts.forge")}>
          <Select
            value={draft.forge}
            onChange={(event) => {
              setError(null);
              setLookupRefused(false);
              setDraft({ ...draft, forge: event.target.value as Forge });
            }}
          >
            {(Object.keys(FORGES) as Forge[]).map((forge) => (
              <option key={forge} value={forge}>
                {forge === "gitlab-self-managed"
                  ? t("admin.accounts.gitlabSelfManaged")
                  : FORGE_LABELS[forge]}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={t("admin.accounts.login")}>
          <Input
            value={draft.login}
            placeholder="octocat"
            onChange={(event) =>
              setDraft({ ...draft, login: event.target.value })
            }
          />
        </Field>
        {selfHosted && (
          <Field label={t("admin.accounts.instance")}>
            <Input
              value={draft.baseUrl}
              placeholder={EXAMPLE_INSTANCE}
              onChange={(event) =>
                setDraft({ ...draft, baseUrl: event.target.value })
              }
            />
          </Field>
        )}
        {asksUserId && (
          <Field label={t("admin.accounts.userId")}>
            <Input
              value={draft.userId}
              inputMode="numeric"
              placeholder="583231"
              aria-invalid={badUserId || undefined}
              onChange={(event) =>
                setDraft({ ...draft, userId: event.target.value })
              }
            />
          </Field>
        )}
      </div>
      {asksUserId && (
        <p
          className="text-xs text-ink-muted"
          data-testid="linked-accounts-user-id-where"
        >
          {t("admin.accounts.userIdHint")}{" "}
          {draft.forge === "github.com"
            ? t("admin.accounts.userIdWhere.githubCom")
            : t(USER_ID_WHERE[provider], {
                instance,
              })}
        </p>
      )}
      {badUserId && <ErrorNote>{t("admin.accounts.userIdInvalid")}</ErrorNote>}
      {error && <ErrorNote>{error}</ErrorNote>}
      <p className="text-xs text-ink-muted">
        {t("admin.accounts.declareNote")}{" "}
        <DocsLink slug="use/projects-and-members" anchor="linked-accounts" />
      </p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" tone="primary" type="submit" disabled={blocked}>
          {t("admin.accounts.declare")}
        </Button>
        <Button size="sm" type="button" onClick={onCancel} disabled={busy}>
          {t("partsA.common.cancel")}
        </Button>
      </div>
    </form>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex min-w-0 flex-col gap-1">
      <span className="text-xs text-ink-muted">{label}</span>
      {children}
    </label>
  );
}

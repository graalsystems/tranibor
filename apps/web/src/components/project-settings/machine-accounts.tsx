// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { DocsLink } from "@/components/docs-link";
import { Button, Card, Code, ErrorNote, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";
import type { ApiToken, ApiTokenCreated, MachineAccount } from "@/lib/types";
import { useMessages } from "@/lib/i18n";

/** Told when a token is issued, with its secret: the Integrations page puts it in its snippets (S62-11). */
export type OnIssued = (
  account: MachineAccount,
  token: ApiTokenCreated,
) => void;

const SLUG = /^[a-z0-9][a-z0-9-]{0,62}$/;

/**
 * The applications that call the A2A door under their own name (ADR 0131): one account per project,
 * `a2a` tokens that expire, each shown once. An account never decides and survives whoever created it.
 */
export function MachineAccounts({
  slug,
  onIssued,
}: {
  slug: string;
  onIssued?: OnIssued;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  // The server pages the list (ADR 0206): "More" asks for the next page by its cursor.
  const listed = useInfiniteQuery({
    queryKey: ["machine-accounts", slug],
    queryFn: ({ pageParam }) =>
      api.machineAccounts(slug, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const accounts = listed.data?.pages.flatMap((page) => page.items ?? []) ?? [];
  const [name, setName] = useState("");
  const refresh = () =>
    client.invalidateQueries({ queryKey: ["machine-accounts", slug] });
  const create = useMutation({
    mutationFn: () => api.createMachineAccount(slug, { slug: name }),
    onSuccess: () => {
      setName("");
      void refresh();
    },
  });
  const valid = SLUG.test(name);
  return (
    <Card title={t("project.machine.title")} data-testid="machine-accounts">
      <p className="mb-3 text-sm text-ink-muted">
        {t("project.machine.intro")}{" "}
        {!onIssued && (
          <Link
            href={`/p/${slug}/integrations/a2a`}
            data-testid="machine-accounts-steps"
          >
            {t("project.machine.steps")}
          </Link>
        )}{" "}
        <DocsLink slug="integrate/a2a" />
      </p>
      {listed.error ? (
        <ErrorNote>{String(listed.error)}</ErrorNote>
      ) : accounts.length === 0 ? (
        <p
          className="text-sm text-ink-muted"
          data-testid="machine-accounts-none"
        >
          {listed.data
            ? t("project.machine.none")
            : t("project.machine.reading")}
        </p>
      ) : (
        <ul className="space-y-4 text-sm">
          {accounts.map((account) => (
            <AccountLine
              key={account.slug}
              slug={slug}
              account={account}
              onChange={refresh}
              onIssued={onIssued}
            />
          ))}
        </ul>
      )}
      {listed.hasNextPage && (
        <div className="mt-3" data-testid="machine-accounts-more">
          <Button
            size="sm"
            disabled={listed.isFetchingNextPage}
            onClick={() => void listed.fetchNextPage()}
          >
            {listed.isFetchingNextPage
              ? t("project.machine.reading")
              : t("project.machine.more")}
          </Button>
        </div>
      )}
      <div className="mt-4 flex items-end gap-2">
        <Field
          label={t("project.machine.new")}
          hint={t("project.machine.newHint")}
          className="min-w-0 flex-1"
        >
          {(props) => (
            <Input
              {...props}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          )}
        </Field>
        <Button
          onClick={() => create.mutate()}
          disabled={!valid || create.isPending}
        >
          {t("project.machine.create")}
        </Button>
      </div>
      {create.error && <ErrorNote>{String(create.error)}</ErrorNote>}
    </Card>
  );
}

function AccountLine({
  slug,
  account,
  onChange,
  onIssued,
}: {
  slug: string;
  account: MachineAccount;
  onChange: () => unknown;
  onIssued?: OnIssued;
}) {
  const { t } = useMessages();
  const [issued, setIssued] = useState<string | null>(null);
  const issue = useMutation({
    mutationFn: () =>
      api.createMachineToken(slug, account.slug, {
        name: `token-${account.tokens.length + 1}`,
      }),
    onSuccess: (token) => {
      setIssued(token.token);
      onIssued?.(account, token);
      void onChange();
    },
  });
  return (
    <li data-testid={`machine-account-${account.slug}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span>
          <strong>{account.display_name}</strong>{" "}
          <span className="text-xs text-ink-muted">
            {t("project.machine.writesPerDay", {
              count: account.writes_per_day,
            })}
          </span>
        </span>
        <span className="flex items-center gap-2">
          <Button onClick={() => issue.mutate()} disabled={issue.isPending}>
            {t("project.machine.issue")}
          </Button>
          <ConfirmedGesture
            confirmer={t("project.machine.removeConfirm")}
            question={t("project.machine.removeQuestion", {
              name: account.display_name,
            })}
            action={() => api.removeMachineAccount(slug, account.slug)}
            onDone={() => void onChange()}
          >
            {t("project.machine.remove")}
          </ConfirmedGesture>
        </span>
      </div>
      {issue.error && <ErrorNote>{String(issue.error)}</ErrorNote>}
      {issued && (
        <p className="mt-1 break-all">
          {t("project.machine.shownOnce")}{" "}
          <Code data-testid={`machine-token-${account.slug}`}>{issued}</Code>
        </p>
      )}
      {account.tokens.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs text-ink-muted">
          {account.tokens.map((token) => (
            <TokenLine
              key={token.id}
              slug={slug}
              account={account.slug}
              token={token}
              onChange={onChange}
            />
          ))}
        </ul>
      )}
    </li>
  );
}

function TokenLine({
  slug,
  account,
  token,
  onChange,
}: {
  slug: string;
  account: string;
  token: ApiToken;
  onChange: () => unknown;
}) {
  const { t } = useMessages();
  return (
    <li className="flex flex-wrap items-center justify-between gap-2">
      <span>
        {t("project.machine.tokenLine", {
          name: token.name,
          expires: token.expires_at?.slice(0, 10) ?? t("project.machine.never"),
          used: token.last_used_at?.slice(0, 10) ?? t("project.machine.never"),
        })}
      </span>
      <ConfirmedGesture
        confirmer={t("project.machine.revokeConfirm")}
        question={t("project.machine.revokeQuestion", { name: token.name })}
        action={() => api.revokeMachineToken(slug, account, token.id)}
        onDone={() => void onChange()}
      >
        {t("project.machine.revoke")}
      </ConfirmedGesture>
    </li>
  );
}

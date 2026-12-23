// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { KeyRound } from "lucide-react";
import {
  Badge,
  Button,
  Card,
  ErrorNote,
  Field,
  Input,
  ReadState,
} from "@/components/ui";
import { DataTable, type DataColumn } from "@/components/data-table";
import { api } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { ApiToken } from "@/lib/types";
import { useTokens } from "@/lib/use-tokens";

/** The page that creates an access token (ADR 0265 §4): its clear text is shown there, once. */
export const NEW_TOKEN_HREF = "/account/tokens/new";

/**
 * The signed-in person's access tokens (OR-1204A-account-lists, ADR 0265): one row per token — its name, what it
 * opens, when it expires, when and by what it was last used — searchable, sortable, in pages; the server pages
 * them (ADR 0206), so Next on the last loaded page asks for the following one. Ticked tokens are revoked
 * together, after a confirmation; creating one opens its own page. They belong to the person, not to the
 * organisation: the list lives on "My account" (`/account`), not in the administration.
 */
export function AccessTokensCard({ className }: { className?: string }) {
  const queryClient = useQueryClient();
  const tokens = useTokens();
  const { t } = useMessages();
  // The instant the page opened: a token is said expired against it, not against each render.
  const [openedAt] = useState(() => Date.now());
  const expired = (token: ApiToken) =>
    token.expires_at != null &&
    new Date(token.expires_at).getTime() <= openedAt;

  const columns: DataColumn<ApiToken>[] = [
    {
      key: "name",
      header: t("shell.tokensCard.name"),
      cell: (token) => (
        <span className="flex flex-wrap items-center gap-2" data-testid="token">
          <KeyRound
            aria-hidden
            className="size-4 shrink-0 text-ink-muted"
            strokeWidth={1.75}
          />
          <span className="font-mono" data-verbatim>
            {token.name}
          </span>
          {expired(token) && (
            <Badge tone="warn" variant="soft">
              {t("shell.tokensCard.expiredBadge")}
            </Badge>
          )}
        </span>
      ),
      sortValue: (token) => token.name,
    },
    {
      key: "opens",
      header: t("shell.tokensCard.col.opens"),
      cell: (token) => (
        <span className="text-xs">{t(tokenScopeSentence(token.scopes))}</span>
      ),
      sortValue: (token) => t(tokenScopeSentence(token.scopes)),
    },
    {
      key: "expires",
      header: t("shell.tokensCard.col.expires"),
      cell: (token) => (
        <span className="text-xs">
          {token.expires_at
            ? t(
                expired(token)
                  ? "shell.tokensCard.expiredOn"
                  : "shell.tokensCard.expiresOn",
                { date: shortDate(token.expires_at) },
              )
            : t("shell.tokensCard.expiresNever")}
        </span>
      ),
      sortValue: (token) => token.expires_at,
    },
    {
      key: "lastUsed",
      header: t("shell.tokensCard.col.lastUsed"),
      cell: (token) => (
        <span className="text-xs">
          {token.last_used_at
            ? t("shell.tokensCard.lastUsedOn", {
                when: relative(token.last_used_at),
              })
            : t("shell.tokensCard.lastUsedNever")}
          {token.last_client && (
            <>
              {" "}
              {t("shell.tokensCard.by")}{" "}
              <span data-verbatim>{token.last_client}</span>
            </>
          )}
        </span>
      ),
      sortValue: (token) => token.last_used_at,
    },
  ];

  // One token, one name, one place (S23-14): "API token", "token for Claude Code" and "MCP client" were
  // three names for the same object. Here, the list of ALL the person's tokens, and their revocation;
  // the integrations and the agents point here.
  return (
    <Card
      title={t("shell.tokensCard.title")}
      info={
        <>
          {t("shell.tokensCard.introBefore")}{" "}
          <Link href="/integrations">{t("shell.nav.connectAssistant")}</Link>{" "}
          {t("shell.tokensCard.or")}{" "}
          <Link href="/agents">{t("shell.nav.agents")}</Link>).
        </>
      }
      id="tokens"
      className={className}
    >
      {tokens.error ? (
        <ErrorNote>{String(tokens.error)}</ErrorNote>
      ) : !tokens.data ? (
        <ReadState lecture={tokens} quoi={t("shell.tokensCard.read")} />
      ) : (
        <DataTable
          rows={tokens.rows}
          columns={columns}
          rowKey={(token) => token.id}
          searchText={(token) =>
            [token.name, token.last_client, t(tokenScopeSentence(token.scopes))]
              .filter(Boolean)
              .join(" ")
          }
          searchPlaceholder={t("shell.tokensCard.search")}
          bulkActions={[
            {
              key: "revoke",
              label: t("shell.tokensCard.revoke"),
              tone: "danger",
              confirm: (rows) =>
                rows.length === 1
                  ? t("shell.tokensCard.revokeQuestion", {
                      name: rows[0]!.name,
                    })
                  : t("shell.tokensCard.revokeManyQuestion", {
                      n: rows.length,
                    }),
              confirmLabel: (rows) =>
                rows.length === 1
                  ? t("shell.tokensCard.revokeConfirm", { name: rows[0]!.name })
                  : t("shell.tokensCard.revokeMany", { n: rows.length }),
              run: async (rows) => {
                try {
                  for (const token of rows) await api.revokeToken(token.id);
                } finally {
                  await queryClient.invalidateQueries({ queryKey: ["tokens"] });
                }
              },
            },
          ]}
          createHref={NEW_TOKEN_HREF}
          createLabel={t("shell.tokensCard.new")}
          empty={t("shell.tokensCard.none")}
          caption={t("shell.tokensCard.yours")}
          more={{
            hasMore: Boolean(tokens.hasNextPage),
            loading: tokens.isFetchingNextPage,
            load: () => tokens.fetchNextPage(),
          }}
        />
      )}
    </Card>
  );
}

/**
 * Create an access token (ADR 0265 §4): a name, 90 days. The clear text exists only on this page, once,
 * after the creation: it is never stored or shown again.
 */
export function NewAccessToken() {
  const queryClient = useQueryClient();
  const router = useRouter();
  const { t } = useMessages();
  const [name, setName] = useState("");
  const [clear, setClear] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function create() {
    setError(null);
    setBusy(true);
    try {
      const created = await api.createToken({
        name: name || "cli",
        expires_in_days: 90,
      });
      setClear(created.token);
      setName("");
      void queryClient.invalidateQueries({ queryKey: ["tokens"] });
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("shell.tokensCard.refused"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={t("shell.tokensCard.new")}>
      <div className="space-y-4">
        {clear ? (
          <div className="space-y-3">
            <div className="border border-line border-l-2 border-l-primary bg-surface p-3 text-sm">
              <p className="text-xs text-ink-muted">
                {t("shell.tokensCard.copyNow")}
              </p>
              <code
                className="block break-all font-mono text-xs"
                data-testid="token-clear"
              >
                {clear}
              </code>
            </div>
            <Button
              tone="primary"
              onClick={() => router.push("/account#tokens")}
            >
              {t("shell.tokensCard.copied")}
            </Button>
          </div>
        ) : (
          <form
            className="max-w-md space-y-3 text-sm"
            onSubmit={(event) => {
              event.preventDefault();
              if (!busy) void create();
            }}
          >
            <Field
              label={t("shell.tokensCard.name")}
              hint={t("shell.tokensCard.nameHint")}
            >
              {(props) => (
                <Input
                  {...props}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="cli"
                />
              )}
            </Field>
            <Button tone="primary" type="submit" disabled={busy}>
              {t("shell.tokensCard.create")}
            </Button>
            {error && <ErrorNote>{error}</ErrorNote>}
          </form>
        )}
        <p className="text-sm">
          <Link href="/account#tokens">{t("shell.tokensCard.back")}</Link>
        </p>
      </div>
    </Card>
  );
}

/** What a token opens, in words (a message key): the API (and the CLI), or an AI client's MCP door. */
function tokenScopeSentence(scopes: string[] | null | undefined): MessageKey {
  const scopeList = scopes ?? [];
  if (scopeList.length > 0 && scopeList.every((s) => s.startsWith("mcp:")))
    return scopeList.includes("mcp:admin")
      ? "shell.tokensCard.scopeMcpAdmin"
      : scopeList.includes("mcp:write")
        ? "shell.tokensCard.scopeMcpWrite"
        : "shell.tokensCard.scopeMcpRead";
  return "shell.tokensCard.scopeApi";
}

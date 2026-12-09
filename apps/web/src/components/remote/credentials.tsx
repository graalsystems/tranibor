// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import {
  Alert,
  Badge,
  Button,
  Card,
  ErrorNote,
  ReadState,
  Field,
  Input,
  Select,
} from "@/components/ui";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { english, type Translate } from "@/components/agents/registry";
import type { RemoteCredential, RemoteCredentialCreate } from "@/lib/types";

/** The name of each kind of credential, a key of the catalogue (ADR 0241): translated where it is shown. */
export const CREDENTIAL_TYPES: Record<RemoteCredential["type"], MessageKey> = {
  oauth2_authorization_code: "agents.credentials.type.oauth",
  bearer: "agents.credentials.type.bearer",
  none: "agents.credentials.type.none",
};

const STATUS_TONE = {
  connected: "ok",
  pending: "waiting",
  error: "danger",
  revoked: "neutral",
} as const;
const STATUS_WORD: Record<RemoteCredential["status"], MessageKey> = {
  connected: "agents.credentials.status.connected",
  pending: "agents.credentials.status.pending",
  error: "agents.credentials.status.error",
  revoked: "agents.credentials.status.revoked",
};

/** What a person reads of a status; `pending` is the one that asks for a gesture. */
export function statusLine(
  credential: RemoteCredential,
  t: Translate = english,
): string {
  switch (credential.status) {
    case "pending":
      return t("agents.credentials.pending");
    case "connected":
      return credential.authorised_as
        ? t("agents.mcpClients.actsAs", { name: credential.authorised_as })
        : t("agents.catalogue.connected");
    case "error":
      return credential.last_error ?? t("agents.credentials.refreshFailed");
    default:
      return t("agents.credentials.revoked");
  }
}

/** The page that adds a credential (ADR 0265 §4). */
export const NEW_CREDENTIAL_HREF = "/admin/remote-agents/credentials/new";

/**
 * The organisation's credentials for remote agents (ADR 0062; OR-1204A-admin-remote-agents, ADR 0265): one row
 * per credential — name, kind, state, host, last refresh — searchable, sortable, in pages the server sends by
 * cursor (Next on the last loaded page asks for the following one). An OAuth credential is registered from an
 * agent card, then a person authorises it from its row: the remote agent acts with THAT person's permissions,
 * which the row says in the open. Ticked credentials are revoked together after a confirmation; adding one
 * opens its own page. No secret is ever shown; reconnecting replaces the sealed one.
 */
export function RemoteCredentials({
  org,
  connected,
  navigate = (url: string) => window.location.assign(url),
}: {
  org: string;
  /** The credential the provider just redirected back from. */
  connected?: string | null;
  navigate?: (url: string) => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const credentials = useInfiniteQuery({
    queryKey: ["remote-credentials", org],
    queryFn: ({ pageParam }) =>
      api.remoteCredentials(org, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const rows = credentials.data?.pages.flatMap((page) => page.items) ?? [];
  const [error, setError] = useState<string | null>(null);
  const refresh = () =>
    client.invalidateQueries({ queryKey: ["remote-credentials", org] });

  const authorize = useMutation({
    mutationFn: (name: string) => api.authorizeRemoteCredential(org, name),
    onSuccess: (authorization) => navigate(authorization.redirect_url),
    onError: (cause) =>
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      ),
  });

  const columns: DataColumn<RemoteCredential>[] = [
    {
      key: "name",
      header: t("agents.common.name"),
      cell: (credential) => (
        <span className="font-mono text-xs" data-verbatim>
          {credential.name}
        </span>
      ),
      sortValue: (credential) => credential.name,
    },
    {
      key: "type",
      header: t("agents.credentials.type"),
      cell: (credential) => (
        <span className="text-xs">{t(CREDENTIAL_TYPES[credential.type])}</span>
      ),
      sortValue: (credential) => t(CREDENTIAL_TYPES[credential.type]),
    },
    {
      key: "status",
      header: t("agents.page.status"),
      cell: (credential) => (
        <>
          <Badge tone={STATUS_TONE[credential.status]}>
            {t(STATUS_WORD[credential.status])}
          </Badge>
          <p
            className="mt-1 text-xs text-ink-muted"
            data-testid={`status-${credential.name}`}
          >
            {statusLine(credential, t)}
          </p>
        </>
      ),
      sortValue: (credential) => t(STATUS_WORD[credential.status]),
    },
    {
      key: "host",
      header: t("agents.credentials.host"),
      cell: (credential) => (
        <span className="font-mono text-xs">{credential.host ?? "—"}</span>
      ),
      sortValue: (credential) => credential.host,
    },
    {
      key: "refreshed",
      header: t("agents.credentials.refreshed"),
      cell: (credential) => (
        <span className="text-xs">
          {credential.last_refresh_at
            ? relative(credential.last_refresh_at)
            : t("agents.credentials.never")}
        </span>
      ),
      sortValue: (credential) => credential.last_refresh_at,
    },
    {
      key: "actions",
      header: <span className="sr-only">{t("agents.common.actions")}</span>,
      align: "right",
      cell: (credential) =>
        credential.type === "oauth2_authorization_code" &&
        credential.status !== "revoked" ? (
          <Button
            size="sm"
            tone={credential.status === "connected" ? "default" : "primary"}
            disabled={authorize.isPending}
            onClick={() => {
              setError(null);
              authorize.mutate(credential.name);
            }}
          >
            {credential.status === "connected"
              ? t("agents.credentials.reconnect")
              : t("agents.catalogue.connect")}
          </Button>
        ) : null,
    },
  ];

  return (
    <div className="space-y-4">
      {connected && (
        <div data-testid="connected-note">
          <Alert tone="ok" title={t("agents.catalogue.connected")}>
            {t("agents.credentials.theCredential")}{" "}
            <span className="font-mono">{connected}</span>{" "}
            {t("agents.credentials.isAuthorised")}
          </Alert>
        </div>
      )}
      <Card title={t("agents.credentials.title")}>
        <p className="mb-3 max-w-3xl text-xs text-ink-muted">
          {t("agents.credentials.intro")}
        </p>
        {credentials.error ? (
          <ErrorNote>{String(credentials.error)}</ErrorNote>
        ) : !credentials.data ? (
          <ReadState lecture={credentials} quoi="the remote credentials" />
        ) : (
          <div data-testid="remote-credentials">
            <DataTable
              rows={rows}
              columns={columns}
              rowKey={(credential) => credential.name}
              searchText={(credential) =>
                [
                  credential.name,
                  credential.host,
                  credential.authorised_as,
                  t(CREDENTIAL_TYPES[credential.type]),
                  t(STATUS_WORD[credential.status]),
                ]
                  .filter(Boolean)
                  .join(" ")
              }
              searchPlaceholder={t("agents.credentials.search")}
              bulkActions={[
                {
                  key: "revoke",
                  label: t("agents.credentials.revoke"),
                  tone: "danger",
                  disabled: (picked) =>
                    picked.every((credential) => credential.status === "revoked"),
                  confirm: (picked) =>
                    picked.length === 1
                      ? t("agents.credentials.revokeQuestion", {
                          name: picked[0]!.name,
                        })
                      : t("agents.credentials.revokeManyQuestion", {
                          n: picked.length,
                        }),
                  confirmLabel: t("agents.credentials.revokeConfirm"),
                  run: async (picked) => {
                    try {
                      for (const credential of picked)
                        if (credential.status !== "revoked")
                          await api.revokeRemoteCredential(org, credential.name);
                    } finally {
                      await refresh();
                    }
                  },
                },
              ]}
              createHref={NEW_CREDENTIAL_HREF}
              createLabel={t("agents.credentials.add")}
              empty={
                <>
                  <span className="block font-medium">
                    {t("agents.credentials.none")}
                  </span>
                  {t("agents.credentials.noneBody")}
                </>
              }
              caption={t("agents.credentials.tableLabel")}
              more={{
                hasMore: Boolean(credentials.hasNextPage),
                loading: credentials.isFetchingNextPage,
                load: () => credentials.fetchNextPage(),
              }}
            />
          </div>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </Card>
    </div>
  );
}

/**
 * Add a credential (ADR 0265 §4): the creation page of the credentials' list. Once added, the page goes back
 * to the list, where an OAuth credential is authorised from its row.
 */
export function NewRemoteCredential({ org }: { org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  return (
    <div className="space-y-4">
      <AddCredential
        org={org}
        onAdded={async () => {
          await client.invalidateQueries({
            queryKey: ["remote-credentials", org],
          });
          router.push("/admin/remote-agents");
        }}
      />
      <p className="text-sm">
        <Link href="/admin/remote-agents">{t("agents.credentials.back")}</Link>
      </p>
    </div>
  );
}

function AddCredential({
  org,
  onAdded,
}: {
  org: string;
  onAdded: () => unknown;
}) {
  const { t } = useMessages();
  const [name, setName] = useState("");
  const [type, setType] = useState<RemoteCredential["type"]>(
    "oauth2_authorization_code",
  );
  const [cardUrl, setCardUrl] = useState("");
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: (body: RemoteCredentialCreate) =>
      api.createRemoteCredential(org, body),
    onSuccess: () => {
      setName("");
      setCardUrl("");
      setToken("");
      setError(null);
      onAdded();
    },
    onError: (cause) =>
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      ),
  });
  const valid =
    /^[a-z][a-z0-9-]{1,62}$/.test(name) &&
    (type === "oauth2_authorization_code"
      ? /^https:\/\//.test(cardUrl)
      : type === "bearer"
        ? token.length > 0
        : true);
  return (
    <Card title={t("agents.credentials.add")}>
      <form
        className="grid max-w-3xl gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (!valid) return;
          create.mutate({
            name,
            type,
            ...(type === "oauth2_authorization_code" && { card_url: cardUrl }),
            ...(type === "bearer" && { token }),
          });
        }}
      >
        <Field
          label={t("agents.common.name")}
          hint={t("agents.credentials.nameHint")}
        >
          {(props) => (
            <Input
              {...props}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="atlassian-rovo"
            />
          )}
        </Field>
        <Field label={t("agents.credentials.type")}>
          {(props) => (
            <Select
              {...props}
              value={type}
              onChange={(e) =>
                setType(e.target.value as RemoteCredential["type"])
              }
            >
              {Object.entries(CREDENTIAL_TYPES).map(([value, label]) => (
                <option key={value} value={value}>
                  {t(label)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {type === "oauth2_authorization_code" && (
          <Field
            label={t("agents.credentials.cardUrl")}
            hint={t("agents.credentials.cardUrlHint")}
          >
            {(props) => (
              <Input
                {...props}
                value={cardUrl}
                onChange={(e) => setCardUrl(e.target.value)}
                placeholder="https://a2a.atlassian.com/.well-known/agent.json"
              />
            )}
          </Field>
        )}
        {type === "bearer" && (
          <Field
            label={t("agents.credentials.token")}
            hint={t("agents.credentials.tokenHint")}
          >
            {(props) => (
              <Input
                {...props}
                type="password"
                autoComplete="off"
                value={token}
                onChange={(e) => setToken(e.target.value)}
              />
            )}
          </Field>
        )}
        <div className="flex items-center gap-3">
          <Button
            type="submit"
            tone="primary"
            disabled={!valid || create.isPending}
          >
            {create.isPending
              ? t("agents.credentials.adding")
              : t("agents.credentials.addIt")}
          </Button>
          {error && <ErrorNote>{error}</ErrorNote>}
        </div>
      </form>
    </Card>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  Alert,
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  ReadState,
  Field,
  Input,
  Select,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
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

/**
 * The organisation's credentials for remote agents (ADR 0062). An OAuth credential is registered from
 * an agent card, then a person authorises it: the remote agent acts with THAT person's permissions,
 * which this page says in the open. No secret is ever shown; reconnecting replaces the sealed one.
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
        <ReadState lecture={credentials} quoi="the remote credentials" />
        {credentials.data && rows.length === 0 && (
          <Empty title={t("agents.credentials.none")}>
            {t("agents.credentials.noneBody")}
          </Empty>
        )}
        {rows.length > 0 && (
          <Table
            aria-label={t("agents.credentials.tableLabel")}
            data-testid="remote-credentials"
          >
            <THead>
              <TR>
                <TH>{t("agents.common.name")}</TH>
                <TH>{t("agents.credentials.type")}</TH>
                <TH>{t("agents.page.status")}</TH>
                <TH>{t("agents.credentials.host")}</TH>
                <TH>{t("agents.credentials.refreshed")}</TH>
                <TH align="right">{t("agents.common.actions")}</TH>
              </TR>
            </THead>
            <TBody>
              {rows.map((credential) => (
                <TR key={credential.name}>
                  <TD className="font-mono text-xs" data-verbatim>
                    {credential.name}
                  </TD>
                  <TD className="text-xs">
                    {t(CREDENTIAL_TYPES[credential.type])}
                  </TD>
                  <TD>
                    <Badge tone={STATUS_TONE[credential.status]}>
                      {t(STATUS_WORD[credential.status])}
                    </Badge>
                    <p
                      className="mt-1 text-xs text-ink-muted"
                      data-testid={`status-${credential.name}`}
                    >
                      {statusLine(credential, t)}
                    </p>
                  </TD>
                  <TD className="font-mono text-xs">
                    {credential.host ?? "—"}
                  </TD>
                  <TD className="text-xs">
                    {credential.last_refresh_at
                      ? relative(credential.last_refresh_at)
                      : t("agents.credentials.never")}
                  </TD>
                  <TD align="right">
                    <span className="inline-flex flex-wrap items-start justify-end gap-2">
                      {credential.type === "oauth2_authorization_code" &&
                        credential.status !== "revoked" && (
                          <Button
                            size="sm"
                            tone={
                              credential.status === "connected"
                                ? "default"
                                : "primary"
                            }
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
                        )}
                      {credential.status !== "revoked" && (
                        <ConfirmedGesture
                          ton="danger"
                          question={t("agents.credentials.revokeQuestion", {
                            name: credential.name,
                          })}
                          confirmer={t("agents.credentials.revokeConfirm")}
                          action={() =>
                            api.revokeRemoteCredential(org, credential.name)
                          }
                          onDone={() => void refresh()}
                        >
                          {t("agents.credentials.revoke")}
                        </ConfirmedGesture>
                      )}
                    </span>
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
        {credentials.hasNextPage && (
          <div className="mt-3">
            <Button
              size="sm"
              onClick={() => void credentials.fetchNextPage()}
              disabled={credentials.isFetchingNextPage}
            >
              {t("agents.common.more")}
            </Button>
          </div>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </Card>
      <AddCredential org={org} onAdded={refresh} />
    </div>
  );
}

function AddCredential({ org, onAdded }: { org: string; onAdded: () => void }) {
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

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  Input,
  ReadState,
} from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { rememberReturn, takeReturn } from "@/lib/connect-return";
import { dayAndTime, relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";

/**
 * Hands the browser to the source's consent page for `connector` (what a connect link opens). `returnTo` is
 * the discussion the person comes from: the landing page takes her back to it (S63-67).
 */
export function startConnection(
  connector: string,
  org: string,
  returnTo?: string | null,
): Promise<void> {
  return assistantsApi.connectAccount(connector, org).then((started) => {
    rememberReturn(returnTo);
    window.location.assign(started.authorization_url);
  });
}

/** The page the consent lands on: goes back to the discussion that asked for the connection, if one did. */
export function ReturnAfterConnection({
  onReturn,
}: {
  onReturn: (path: string) => void;
}) {
  useEffect(() => {
    const path = takeReturn();
    if (path) onReturn(path);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

/** Where a connect link lands: asks the API for the authorization URL and goes there. */
export function ConnectAccountRedirect({
  connector,
  org,
  returnTo,
}: {
  connector: string;
  org: string;
  returnTo?: string | null;
}) {
  const { t } = useMessages();
  // Read by the effect without being one of its dependencies: the locale settling must not start a second redirect.
  const translator = useRef(t);
  useEffect(() => {
    translator.current = t;
  });
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!org) return;
    startConnection(connector, org, returnTo).catch((cause) =>
      setError(
        cause instanceof Error
          ? cause.message
          : translator.current("assistants.accounts.startFailed"),
      ),
    );
  }, [connector, org, returnTo]);
  if (!org) return <ErrorNote>{t("assistants.accounts.noOrg")}</ErrorNote>;
  if (error) return <ErrorNote>{error}</ErrorNote>;
  return (
    <p className="text-sm text-ink-muted">
      {t("assistants.accounts.redirecting", { connector })}
    </p>
  );
}

/**
 * My connected accounts: what the assistants may read as me. Connect goes through the authorization
 * URL the API returns; revoking forgets the token. `org` narrows the list to one organisation.
 */
export function ConnectedAccounts({ org }: { org?: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const accounts = useQuery({
    queryKey: ["connected-accounts"],
    queryFn: assistantsApi.connectedAccounts,
  });
  const [connector, setConnector] = useState("");
  const [error, setError] = useState<string | null>(null);
  const items = (accounts.data?.items ?? []).filter(
    (a) => !org || a.org === org,
  );
  async function connect(name: string, where: string) {
    setError(null);
    try {
      await startConnection(name, where);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.accounts.startFailed"),
      );
    }
  }
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-muted">{t("assistants.accounts.intro")}</p>
      <ReadState lecture={accounts} quoi={t("assistants.accounts.reading")} />
      {error && <ErrorNote>{error}</ErrorNote>}
      {accounts.data && items.length === 0 && (
        <Empty title={t("assistants.accounts.emptyTitle")}>
          {t("assistants.accounts.empty")}
        </Empty>
      )}
      {items.map((a) => (
        <Card
          key={`${a.org}/${a.connector}`}
          padding="sm"
          title={a.connector}
          verbatimTitle
          eyebrow={a.org}
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-1 text-sm">
              <Badge tone={a.status === "connected" ? "succeeded" : "waiting"}>
                {a.status === "connected"
                  ? t("assistants.accounts.connected")
                  : t("assistants.accounts.reconnectNeeded")}
              </Badge>
              {a.subject && (
                <p className="text-ink-muted">
                  {t("assistants.accounts.as", { subject: a.subject })}
                </p>
              )}
              <p className="text-xs text-ink-muted">
                {a.scopes.length
                  ? t("assistants.accounts.scopes", {
                      scopes: a.scopes.join(", "),
                    })
                  : t("assistants.accounts.noScope")}
                {a.last_used_at
                  ? t("assistants.accounts.lastUsed", {
                      when: relative(a.last_used_at),
                    })
                  : ""}
              </p>
              {a.status === "connected" && a.ends_at && (
                <p className="text-xs text-ink-muted">
                  {t("assistants.accounts.endsOn", {
                    when: dayAndTime(a.ends_at),
                  })}
                </p>
              )}
            </div>
            <div className="flex gap-2">
              {a.status !== "connected" && (
                <Button
                  size="sm"
                  tone="primary"
                  onClick={() => void connect(a.connector, a.org)}
                >
                  {t("assistants.accounts.reconnect")}
                </Button>
              )}
              <ConfirmedGesture
                question={t("assistants.accounts.revokeQuestion", {
                  connector: a.connector,
                })}
                confirmer={t("assistants.accounts.revoke")}
                action={async () => {
                  await assistantsApi.disconnectAccount(a.connector, a.org);
                  await client.invalidateQueries({
                    queryKey: ["connected-accounts"],
                  });
                }}
              >
                {t("assistants.accounts.revoke")}
              </ConfirmedGesture>
            </div>
          </div>
        </Card>
      ))}
      {org && (
        <form
          className="flex items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (connector.trim()) void connect(connector.trim(), org);
          }}
        >
          <label className="space-y-1 text-xs text-ink-muted">
            {t("assistants.accounts.connector")}
            <Input
              value={connector}
              onChange={(e) => setConnector(e.target.value)}
              placeholder="bank-accounts"
            />
          </label>
          <Button type="submit" disabled={!connector.trim()}>
            {t("assistants.accounts.connect")}
          </Button>
        </form>
      )}
    </div>
  );
}

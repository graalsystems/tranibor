// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  egressFlag,
  useEgressGuard,
} from "@/components/egress/egress-provider";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Button, Card, ErrorNote, Field, Input, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  AUTH_TYPES,
  authTypeLabel,
  directMcpConnectors,
  endpointProblem,
  MODES,
  modeLabel,
  modeNote,
  SERVER_PATTERN,
  type GatewayAuthType,
  type GatewayMode,
  type GatewayRouting,
} from "@/lib/mcp-gateway";
import type {
  McpGateway,
  McpGatewayAssertion,
  McpGatewayPut,
  McpGatewayTest,
} from "@/lib/types";

const message = (cause: unknown, t: (key: MessageKey) => string) =>
  cause instanceof Error ? cause.message : t("admin.policyCeiling.refused");

/**
 * The organisation's MCP gateway (ADR 0105): Tranibor consumes one, it never is one. The secret is
 * write-only (ADR 0058): the field never holds the stored one, an empty field keeps it, and only
 * `secret_set` comes back. Administrators only: the API refuses the others (403), so the card does
 * not render for them.
 */
export function McpGatewayCard({
  org,
  canEdit,
}: {
  org: string;
  canEdit: boolean;
}) {
  const { t } = useMessages();
  const state = useQuery({
    queryKey: ["mcp-gateway", org],
    queryFn: () => api.mcpGateway(org),
    enabled: canEdit,
  });
  if (!canEdit) return null;
  return (
    <Card title={t("admin.gateway.title")}>
      {state.data ? (
        <>
          {/* Keyed by what is stored: a save, or a removal, resets the form to it and empties the secret field. */}
          <GatewayForm
            key={`${state.data.updated_at ?? ""}|${state.data.gateway ? "set" : "none"}`}
            org={org}
            stored={state.data.gateway}
          />
          <AssertionBlock org={org} assertion={state.data.assertion} />
        </>
      ) : state.isError ? (
        <ErrorNote>{message(state.error, t)}</ErrorNote>
      ) : (
        <p className="text-sm text-ink-muted">{t("admin.common.loading")}</p>
      )}
    </Card>
  );
}

function GatewayForm({
  org,
  stored,
}: {
  org: string;
  stored: McpGateway | null;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const guard = useEgressGuard();
  const connectors = useQuery({
    queryKey: ["org-connectors", org, "mcp-direct"],
    queryFn: () =>
      api.orgConnectors(org, { kind: "mcp", type: "mcp", limit: 200 }),
    select: (page) => page.items,
  });
  const [mode, setMode] = useState<GatewayMode>(stored?.mode ?? "available");
  const [endpoint, setEndpoint] = useState(stored?.endpoint ?? "");
  const [routing, setRouting] = useState<GatewayRouting>(
    stored?.routing ?? "path",
  );
  const [serverHeader, setServerHeader] = useState(stored?.server_header ?? "");
  const [authType, setAuthType] = useState<GatewayAuthType>(
    stored?.auth.type ?? "bearer",
  );
  const [headerName, setHeaderName] = useState(stored?.auth.header_name ?? "");
  const [tokenUrl, setTokenUrl] = useState(stored?.auth.token_url ?? "");
  const [clientId, setClientId] = useState(stored?.auth.client_id ?? "");
  const [scope, setScope] = useState(stored?.auth.scope ?? "");
  const [resource, setResource] = useState(stored?.auth.resource ?? "");
  const [tokenAudience, setTokenAudience] = useState(
    stored?.auth.token_audience ?? "",
  );
  const [audience, setAudience] = useState(stored?.audience ?? "");
  const [identityHeader, setIdentityHeader] = useState(
    stored?.identity_header ?? "",
  );
  const [timeoutS, setTimeoutS] = useState(String(stored?.timeout_s ?? 30));
  const [secret, setSecret] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [server, setServer] = useState("");
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<McpGatewayTest | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  const needsSecret =
    AUTH_TYPES.find((a) => a.value === authType)?.needsSecret ?? false;
  const secretSet = stored?.secret_set ?? false;
  const endpointError =
    endpoint.trim() === "" ? null : endpointProblem(endpoint.trim(), routing);
  const timeout = Number(timeoutS);
  const timeoutError =
    Number.isInteger(timeout) && timeout >= 1 && timeout <= 300
      ? null
      : t("admin.gateway.timeoutError");
  const authComplete =
    (authType !== "header" || headerName.trim() !== "") &&
    (authType !== "oauth_client_credentials" ||
      (tokenUrl.trim() !== "" && clientId.trim() !== "")) &&
    (authType !== "jwt_assertion" || audience.trim() !== "");
  const valid =
    endpoint.trim() !== "" &&
    !endpointError &&
    !timeoutError &&
    (routing !== "header" || serverHeader.trim() !== "") &&
    authComplete &&
    (!needsSecret || secretSet || secret !== "");

  const direct =
    mode === "required" ? directMcpConnectors(connectors.data ?? []) : [];
  const refresh = () =>
    client.invalidateQueries({ queryKey: ["mcp-gateway", org] });

  async function save() {
    setError(null);
    setSaved(false);
    setBusy(true);
    const opt = (v: string) => (v.trim() === "" ? null : v.trim());
    const body: McpGatewayPut = {
      mode,
      endpoint: endpoint.trim(),
      routing,
      server_header: routing === "header" ? opt(serverHeader) : null,
      auth: {
        type: authType,
        ...(authType === "header" ? { header_name: opt(headerName) } : {}),
        ...(authType === "oauth_client_credentials"
          ? {
              token_url: opt(tokenUrl),
              client_id: opt(clientId),
              scope: opt(scope),
              resource: opt(resource),
              token_audience: opt(tokenAudience),
            }
          : {}),
      },
      audience: opt(audience),
      identity_header: opt(identityHeader),
      timeout_s: timeout,
      // Empty keeps the stored secret: the key is absent, never an empty string.
      ...(secret === "" ? {} : { secret }),
    };
    try {
      await guard(
        (allow) => api.putMcpGateway(org, { ...body, ...egressFlag(allow) }),
        {
          gesture: t("admin.gateway.gesture"),
          origin: `mcp-gateway:${org}`,
          reason: "The organisation's MCP gateway is reached at this host.",
        },
      );
      setSaved(true);
      setTest(null);
      await refresh();
    } catch (cause) {
      setError(message(cause, t));
    } finally {
      setBusy(false);
    }
  }

  async function runTest() {
    setTesting(true);
    setTest(null);
    setTestError(null);
    try {
      setTest(await api.testMcpGateway(org, { server: server.trim() }));
    } catch (cause) {
      setTestError(message(cause, t));
    } finally {
      setTesting(false);
    }
  }

  return (
    <div className="space-y-3 text-sm">
      <p className="text-ink-muted">{t("admin.gateway.intro", { org })}</p>
      <div className="grid gap-3 sm:grid-cols-2 [&>*]:min-w-0">
        <Field label={t("admin.egress.mode")} hint={modeNote(mode)}>
          {(props) => (
            <Select
              {...props}
              value={mode}
              onChange={(e) => setMode(e.target.value as GatewayMode)}
            >
              {MODES.map((m) => (
                <option key={m.value} value={m.value}>
                  {modeLabel(m.value)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={t("admin.connectorFields.timeout")} error={timeoutError}>
          {(props) => (
            <Input
              {...props}
              inputMode="numeric"
              value={timeoutS}
              onChange={(e) => setTimeoutS(e.target.value)}
            />
          )}
        </Field>
      </div>
      {mode === "required" && direct.length > 0 && (
        <div
          className="rounded border border-line border-l-2 border-l-warn p-2"
          role="alert"
        >
          <p>{t("admin.gateway.directWarning")}</p>
          <ul className="list-disc pl-5">
            {direct.map((c) => (
              <li key={c.name}>
                <code>{c.name}</code>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2 [&>*]:min-w-0">
        <Field
          label={t("admin.connectorFields.endpoint")}
          hint={t("admin.gateway.endpointHint", { server: "{server}" })}
          error={endpointError}
          className="sm:col-span-2"
        >
          {(props) => (
            <Input
              {...props}
              value={endpoint}
              onChange={(e) => setEndpoint(e.target.value)}
              placeholder="https://gateway.example.com/mcp/{server}"
              autoComplete="off"
            />
          )}
        </Field>
        <Field
          label={t("admin.gateway.routing")}
          hint={t("admin.gateway.routingHint")}
        >
          {(props) => (
            <Select
              {...props}
              value={routing}
              onChange={(e) => setRouting(e.target.value as GatewayRouting)}
            >
              <option value="path">{t("admin.gateway.inPath")}</option>
              <option value="header">{t("admin.gateway.inHeader")}</option>
            </Select>
          )}
        </Field>
        {routing === "header" && (
          <Field
            label={t("admin.gateway.serverHeader")}
            hint={t("admin.gateway.serverHeaderHint")}
          >
            {(props) => (
              <Input
                {...props}
                value={serverHeader}
                onChange={(e) => setServerHeader(e.target.value)}
                autoComplete="off"
              />
            )}
          </Field>
        )}
        <Field label={t("admin.gateway.authType")}>
          {(props) => (
            <Select
              {...props}
              value={authType}
              onChange={(e) => setAuthType(e.target.value as GatewayAuthType)}
            >
              {AUTH_TYPES.map((a) => (
                <option key={a.value} value={a.value}>
                  {authTypeLabel(a.value)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {authType === "header" && (
          <Field
            label={t("admin.gateway.headerName")}
            hint={t("admin.gateway.headerNameHint")}
          >
            {(props) => (
              <Input
                {...props}
                value={headerName}
                onChange={(e) => setHeaderName(e.target.value)}
                autoComplete="off"
              />
            )}
          </Field>
        )}
        {authType === "oauth_client_credentials" && (
          <>
            <Field label={t("admin.gateway.tokenUrl")}>
              {(props) => (
                <Input
                  {...props}
                  value={tokenUrl}
                  onChange={(e) => setTokenUrl(e.target.value)}
                  autoComplete="off"
                />
              )}
            </Field>
            <Field label={t("admin.gateway.clientId")}>
              {(props) => (
                <Input
                  {...props}
                  value={clientId}
                  onChange={(e) => setClientId(e.target.value)}
                  autoComplete="off"
                />
              )}
            </Field>
            <Field label={t("admin.gateway.scope")}>
              {(props) => (
                <Input
                  {...props}
                  value={scope}
                  onChange={(e) => setScope(e.target.value)}
                  autoComplete="off"
                />
              )}
            </Field>
            <Field
              label={t("admin.gateway.resource")}
              hint={t("admin.gateway.resourceHint")}
            >
              {(props) => (
                <Input
                  {...props}
                  value={resource}
                  onChange={(e) => setResource(e.target.value)}
                  autoComplete="off"
                />
              )}
            </Field>
            <Field label={t("admin.gateway.tokenAudience")}>
              {(props) => (
                <Input
                  {...props}
                  value={tokenAudience}
                  onChange={(e) => setTokenAudience(e.target.value)}
                  autoComplete="off"
                />
              )}
            </Field>
          </>
        )}
        {needsSecret && (
          <Field
            label={t("admin.gateway.secret")}
            hint={
              secretSet
                ? t("admin.gateway.secretKeep")
                : t("admin.proxy.passwordFirst")
            }
          >
            {(props) => (
              <div className="flex min-w-0 items-center gap-2">
                <Input
                  {...props}
                  type="password"
                  autoComplete="new-password"
                  value={secret}
                  onChange={(e) => setSecret(e.target.value)}
                />
                {secretSet && (
                  <span className="text-xs text-ok">
                    {t("admin.proxy.set")}
                  </span>
                )}
              </div>
            )}
          </Field>
        )}
        <Field
          label={t("admin.gateway.audience")}
          hint={
            authType === "jwt_assertion"
              ? t("admin.gateway.audienceRequired")
              : t("admin.gateway.audienceHint")
          }
          error={
            authType === "jwt_assertion" && audience.trim() === ""
              ? t("admin.gateway.audienceError")
              : null
          }
        >
          {(props) => (
            <Input
              {...props}
              value={audience}
              onChange={(e) => setAudience(e.target.value)}
              autoComplete="off"
            />
          )}
        </Field>
        <Field
          label={t("admin.gateway.identityHeader")}
          hint={t("admin.gateway.identityHeaderHint")}
        >
          {(props) => (
            <Input
              {...props}
              value={identityHeader}
              onChange={(e) => setIdentityHeader(e.target.value)}
              autoComplete="off"
            />
          )}
        </Field>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          tone="primary"
          onClick={() => void save()}
          disabled={!valid || busy}
        >
          {t("admin.gateway.save")}
        </Button>
        {stored && (
          <ConfirmedGesture
            tonDuBouton="danger"
            question={t("admin.gateway.removeQuestion")}
            confirmer={t("admin.gateway.removeConfirm")}
            action={async () => {
              try {
                await api.deleteMcpGateway(org);
              } catch (cause) {
                const problem =
                  cause instanceof ApiError ? cause.problem : null;
                if (
                  cause instanceof ApiError &&
                  cause.status === 409 &&
                  problem?.code === "gateway_in_use"
                )
                  throw new Error(
                    t("admin.gateway.stillUsed", {
                      list:
                        (problem.connectors ?? []).join(", ") ||
                        t("admin.gateway.someConnectors"),
                    }),
                  );
                throw cause;
              }
              await refresh();
            }}
          >
            {t("admin.proxy.remove")}
          </ConfirmedGesture>
        )}
        {saved && (
          <span className="text-sm text-ok">{t("admin.gateway.saved")}</span>
        )}
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
      {stored && (
        <div className="flex flex-wrap items-end gap-2">
          <Field
            label={t("admin.gateway.serverToTest")}
            hint={t("admin.gateway.serverToTestHint")}
          >
            {(props) => (
              <Input
                {...props}
                value={server}
                onChange={(e) => setServer(e.target.value)}
                autoComplete="off"
                placeholder="supplier"
              />
            )}
          </Field>
          <Button
            onClick={() => void runTest()}
            disabled={testing || !SERVER_PATTERN.test(server.trim())}
          >
            {testing ? t("admin.proxy.testing") : t("admin.gateway.test")}
          </Button>
        </div>
      )}
      {testError && <ErrorNote>{testError}</ErrorNote>}
      {test &&
        (test.ok ? (
          <p className="text-sm text-ok" role="status">
            {t("admin.gateway.testOk", {
              server: String(test.server_info?.name ?? test.server),
              version: String(
                test.server_info?.version ??
                  test.protocol_version ??
                  t("admin.proxy.unknown"),
              ),
              tools: test.tools ?? 0,
              elapsed: test.elapsed_ms,
            })}
          </p>
        ) : (
          <ErrorNote>
            {t("admin.proxy.testFailed", {
              elapsed: test.elapsed_ms,
              reason: test.error ?? t("admin.proxy.noReason"),
            })}
          </ErrorNote>
        ))}
    </div>
  );
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const { t } = useMessages();
  return (
    <Button
      size="sm"
      aria-label={label}
      onClick={() => void navigator.clipboard?.writeText(text)}
    >
      {t("admin.gateway.copy")}
    </Button>
  );
}

/** What to give the gateway so it can verify the identity Tranibor signs, and the keys behind it (ADR 0105). */
function AssertionBlock({
  org,
  assertion,
}: {
  org: string;
  assertion: McpGatewayAssertion;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  return (
    <div className="mt-4 space-y-2 border-t border-line pt-3 text-sm">
      <h3 className="font-medium">{t("admin.gateway.assertion")}</h3>
      <p className="text-ink-muted">{t("admin.gateway.assertionIntro")}</p>
      <dl className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <dt className="text-ink-muted">{t("admin.gateway.issuer")}</dt>
          <dd className="min-w-0 break-all">
            <code>{assertion.issuer}</code>
          </dd>
          <CopyButton
            text={assertion.issuer}
            label={t("admin.gateway.copyIssuer")}
          />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <dt className="text-ink-muted">{t("admin.gateway.jwksUrl")}</dt>
          <dd className="min-w-0 break-all">
            <code>{assertion.jwks_url}</code>
          </dd>
          <CopyButton
            text={assertion.jwks_url}
            label={t("admin.gateway.copyJwks")}
          />
        </div>
      </dl>
      {assertion.keys.length === 0 ? (
        <p className="text-ink-muted">{t("admin.gateway.noKey")}</p>
      ) : (
        <ul className="list-disc pl-5">
          {assertion.keys.map((k) => (
            <li key={k.kid}>
              <code className="break-all">{k.kid}</code>
              {t("admin.gateway.keyCreated", { date: k.created_at })}
              {k.current ? t("admin.gateway.current") : ""}
            </li>
          ))}
        </ul>
      )}
      <ConfirmedGesture
        question={t("admin.gateway.rotateQuestion")}
        confirmer={t("admin.gateway.rotateConfirm")}
        ton="primary"
        tonDuBouton="default"
        action={async () => {
          await api.rotateMcpGatewayAssertionKey(org);
          await client.invalidateQueries({ queryKey: ["mcp-gateway", org] });
        }}
      >
        {t("admin.gateway.rotate")}
      </ConfirmedGesture>
    </div>
  );
}

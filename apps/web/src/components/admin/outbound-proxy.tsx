// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Button, Disclosure, ErrorNote, Field, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  endpointProblem,
  PROXY_KINDS,
  proxyKindLabel,
  proxyKindNote,
  type ProxyKind,
} from "@/lib/outbound-proxy";
import { richMessage } from "./rich-message";
import type {
  OutboundProxy,
  OutboundProxyPut,
  OutboundProxyTest,
} from "@/lib/types";

const ALL_KINDS = PROXY_KINDS.map((k) => k.value);

/**
 * The organisation's one outbound proxy for its web search and web reading (ADR 0087). The password
 * is write-only (ADR 0058): the field never holds the stored one, an empty field keeps it, and only
 * `password_set` comes back. Administrators only: the API refuses the others (403), so the card does
 * not render for them.
 */
export function OutboundProxyCard({
  org,
  canEdit,
}: {
  org: string;
  canEdit: boolean;
}) {
  const { t } = useMessages();
  const state = useQuery({
    queryKey: ["outbound-proxy", org],
    queryFn: () => api.outboundProxy(org),
    enabled: canEdit,
  });
  if (!canEdit) return null;
  return (
    <Disclosure
      title={<h2 className="inline">{t("admin.proxy.title")}</h2>}
      summary={
        !state.data
          ? undefined
          : !state.data.proxy
            ? t("admin.proxy.summaryNone")
            : state.data.proxy.enabled
              ? state.data.proxy.endpoint
              : t("admin.proxy.summaryOff", {
                  endpoint: state.data.proxy.endpoint,
                })
      }
    >
      {state.data ? (
        // Keyed by what is stored: a save, or a removal, resets the form to it and empties the password field.
        <ProxyForm
          key={`${state.data.updated_at ?? ""}|${state.data.proxy ? "set" : "none"}`}
          org={org}
          stored={state.data.proxy}
        />
      ) : state.isError ? (
        <ErrorNote>
          {state.error instanceof Error
            ? state.error.message
            : t("admin.policyCeiling.refused")}
        </ErrorNote>
      ) : (
        <p className="text-sm text-ink-muted">{t("admin.common.loading")}</p>
      )}
    </Disclosure>
  );
}

function ProxyForm({
  org,
  stored,
}: {
  org: string;
  stored: OutboundProxy | null;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [enabled, setEnabled] = useState(stored?.enabled ?? true);
  const [endpoint, setEndpoint] = useState(stored?.endpoint ?? "");
  const [scheme, setScheme] = useState<"http" | "https">(
    stored?.scheme ?? "http",
  );
  const [username, setUsername] = useState(stored?.username ?? "");
  const [password, setPassword] = useState("");
  const [kinds, setKinds] = useState<ProxyKind[]>(
    stored?.applies_to ?? ALL_KINDS,
  );
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<OutboundProxyTest | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  const passwordSet = stored?.password_set ?? false;
  const endpointError =
    endpoint === "" ? null : endpointProblem(endpoint.trim());
  const valid =
    endpoint.trim() !== "" &&
    !endpointError &&
    username.length <= 512 &&
    (passwordSet || password !== "") &&
    kinds.length > 0;

  const refresh = () =>
    client.invalidateQueries({ queryKey: ["outbound-proxy", org] });

  async function save() {
    setError(null);
    setSaved(false);
    setBusy(true);
    const body: OutboundProxyPut = {
      enabled,
      endpoint: endpoint.trim(),
      scheme,
      username,
      applies_to: ALL_KINDS.filter((k) => kinds.includes(k)),
      // Empty keeps the stored password: the key is absent, never an empty string.
      ...(password === "" ? {} : { password }),
    };
    try {
      await api.putOutboundProxy(org, body);
      setSaved(true);
      setTest(null);
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function runTest() {
    setTesting(true);
    setTest(null);
    setTestError(null);
    try {
      setTest(await api.testOutboundProxy(org));
    } catch (cause) {
      setTestError(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    } finally {
      setTesting(false);
    }
  }

  return (
    <div className="space-y-3 text-sm">
      <p className="text-ink-muted">{t("admin.proxy.intro", { org })}</p>
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          role="switch"
          checked={enabled}
          onChange={(e) => setEnabled(e.target.checked)}
        />
        <span>{t("admin.proxy.enabled")}</span>
      </label>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label={t("admin.connectorFields.endpoint")}
          hint={t("admin.proxy.endpointHint")}
          error={endpointError}
        >
          {(props) => (
            <Input
              {...props}
              value={endpoint}
              onChange={(e) => setEndpoint(e.target.value)}
              placeholder="gate.example.com:7000"
              autoComplete="off"
            />
          )}
        </Field>
        <Field
          label={t("admin.proxy.scheme")}
          hint={t("admin.proxy.schemeHint")}
        >
          {(props) => (
            <Select
              {...props}
              value={scheme}
              onChange={(e) => setScheme(e.target.value as "http" | "https")}
            >
              <option value="http">http</option>
              <option value="https">https</option>
            </Select>
          )}
        </Field>
        <Field
          label={t("admin.proxy.username")}
          hint={t("admin.proxy.usernameHint")}
          error={username.length > 512 ? t("admin.proxy.tooLong") : null}
        >
          {(props) => (
            <Input
              {...props}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="off"
            />
          )}
        </Field>
        <Field
          label={t("admin.proxy.password")}
          hint={
            passwordSet
              ? t("admin.proxy.passwordKeep")
              : t("admin.proxy.passwordFirst")
          }
        >
          {(props) => (
            <div className="flex items-center gap-2">
              <Input
                {...props}
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              {passwordSet && (
                <span className="text-xs text-ok">{t("admin.proxy.set")}</span>
              )}
            </div>
          )}
        </Field>
      </div>
      <fieldset className="space-y-1.5">
        <legend className="text-xs font-medium text-ink-muted">
          {t("admin.proxy.appliesTo")}
        </legend>
        {PROXY_KINDS.map(({ value }) => {
          const note = proxyKindNote(value);
          return (
            <label key={value} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={kinds.includes(value)}
                onChange={(e) =>
                  setKinds(
                    e.target.checked
                      ? [...kinds, value]
                      : kinds.filter((k) => k !== value),
                  )
                }
              />
              <span>
                {proxyKindLabel(value)}
                {note && <span className="text-ink-muted"> — {note}</span>}
              </span>
            </label>
          );
        })}
        {kinds.length === 0 && (
          <p className="text-xs text-danger-text">{t("admin.proxy.chooseKind")}</p>
        )}
      </fieldset>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          tone="primary"
          onClick={() => void save()}
          disabled={!valid || busy}
        >
          {t("admin.proxy.save")}
        </Button>
        {stored && (
          <Button
            onClick={() => void runTest()}
            disabled={testing}
            title={t("admin.proxy.testTitle")}
          >
            {testing ? t("admin.proxy.testing") : t("admin.proxy.test")}
          </Button>
        )}
        {stored && (
          <ConfirmedGesture
            tonDuBouton="danger"
            question={t("admin.proxy.removeQuestion")}
            confirmer={t("admin.proxy.removeConfirm")}
            action={async () => {
              await api.deleteOutboundProxy(org);
              await refresh();
            }}
          >
            {t("admin.proxy.remove")}
          </ConfirmedGesture>
        )}
        {saved && (
          <span className="text-sm text-ok">{t("admin.proxy.saved")}</span>
        )}
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
      {testError && <ErrorNote>{testError}</ErrorNote>}
      {test &&
        (test.ok ? (
          <p className="text-sm text-ok" role="status">
            {richMessage(
              t("admin.proxy.testOk", {
                country: test.country ?? t("admin.proxy.unknown"),
                elapsed: test.elapsed_ms,
              }),
              { ip: <code>{test.exit_ip ?? t("admin.proxy.unknown")}</code> },
            )}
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

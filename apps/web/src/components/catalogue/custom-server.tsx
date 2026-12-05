// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { egressFlag, useEgressGuard } from "@/components/egress/egress-provider";
import {
  bodyOfDrafts,
  EMPTY_DRAFT,
  problemOfDraft,
  SecretField,
  type SecretDraft,
} from "@/components/secret-field";
import { Badge, Button, ErrorNote, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { discoverySummary } from "@/lib/discovery";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { McpCatalogueUserConsent, McpServerProbe } from "@/lib/types";

const CONNECTOR_NAME = /^[a-z][a-z0-9-]{1,62}$/;
const AUTH_LABEL: Record<McpServerProbe["auth"], MessageKey> = {
  none: "assistants.mcp.custom.authNone",
  bearer: "assistants.mcp.custom.authBearer",
  oauth: "assistants.mcp.custom.authOauth",
};

/**
 * The connector configuration a per-person sign-in declares (ADR 0135, ADR 0261): the same shape the
 * catalogue's install writes, for a server that is not in the catalogue. A client the server registered
 * with a secret is not offered here: that secret must be sealed, which only the catalogue's install does.
 */
export function consentConfig(url: string, consent: McpCatalogueUserConsent): Record<string, unknown> {
  const settings: Record<string, unknown> = {
    authorization_endpoint: consent.authorization_endpoint,
    token_endpoint: consent.token_endpoint,
    client_id: consent.client_id,
    scopes: consent.scopes ?? [],
  };
  if (consent.revocation_endpoint) settings.revocation_endpoint = consent.revocation_endpoint;
  if (consent.resource) settings.resource = consent.resource;
  return { url, identity_modes: ["user_consent"], user_consent: settings };
}

/**
 * Add an MCP server that is not in the library (2026-12-02): its address is probed first (ADR 0261:
 * what the server says it is, how it signs in, its tools when it lists them openly), then it is declared
 * through the same door as a catalogue entry: an organisation `mcp` connector, its tools born closed.
 */
export function CustomServerForm({
  org,
  onDone,
  initialUrl = "",
  onInstalled,
}: {
  org: string;
  onDone: () => void;
  /** An address asked for by a member (ADR 0267): the form opens on it, to be checked. */
  initialUrl?: string;
  /** Told the connector's name once it is declared, before the console moves on (it closes the request). */
  onInstalled?: (connector: string) => Promise<void>;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const guard = useEgressGuard();
  const [url, setUrl] = useState(initialUrl);
  const [probe, setProbe] = useState<McpServerProbe | null>(null);
  const [name, setName] = useState("");
  const [secret, setSecret] = useState<SecretDraft>(EMPTY_DRAFT);
  const [availability, setAvailability] = useState<"selected_projects" | "all_projects">("selected_projects");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const gesture = {
    gesture: t("assistants.mcp.custom.gesture"),
    origin: "mcp-custom",
    reason: t("assistants.mcp.custom.reason"),
  };

  async function check() {
    setError(null);
    setProbe(null);
    setBusy(true);
    try {
      const found = await guard((allow) => api.probeMcpServer(org, { url: url.trim(), ...egressFlag(allow) }), gesture);
      setProbe(found);
      setName(CONNECTOR_NAME.test(found.suggested_name) ? found.suggested_name : "");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("assistants.mcp.custom.unreachable"));
    } finally {
      setBusy(false);
    }
  }

  async function install() {
    if (!probe) return;
    setError(null);
    setBusy(true);
    let created = name;
    try {
      let config: Record<string, unknown> = { url: probe.url };
      let secrets: { secret_refs: Record<string, string>; secret_values?: Record<string, string> } = { secret_refs: {} };
      if (probe.auth === "oauth") {
        const consent = await guard(
          (allow) => api.registerMcpOAuthClient(org, { url: probe.url, ...egressFlag(allow) }),
          gesture,
        );
        if (consent.client_secret) throw new Error(t("assistants.mcp.custom.secretIssued"));
        config = consentConfig(probe.url, consent);
      } else if (probe.auth === "bearer") {
        const { secret_values, secret_refs } = bodyOfDrafts({ token: secret });
        secrets = Object.keys(secret_values).length ? { secret_refs, secret_values } : { secret_refs };
      }
      const connector = await guard(
        (allow) =>
          api.createOrgConnector(org, {
            name,
            type: "mcp",
            kind: "mcp",
            config,
            ...secrets,
            availability,
            ...egressFlag(allow),
          }),
        gesture,
      );
      created = connector.name;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("assistants.mcp.custom.refused"));
      setBusy(false);
      return;
    }
    await client.invalidateQueries({ queryKey: ["org-connectors", org] });
    // The connector stands whatever happens to the request: a refused close is the request's to show.
    await onInstalled?.(created).catch(() => undefined);
    let summary = "";
    try {
      summary = discoverySummary(await api.discoverConnectorOperations(org, created));
    } catch (cause) {
      summary =
        cause instanceof Error
          ? t("assistants.mcp.discoveryFailed", { message: cause.message })
          : t("assistants.mcp.discoveryFailedPlain");
    }
    onDone();
    router.push(`/connectors/installed/${encodeURIComponent(created)}?discovery=${encodeURIComponent(summary)}`);
  }

  const blocked = probe?.auth === "oauth" && !probe.per_person_sign_in;
  const needsSecret = probe?.auth === "bearer";
  const ready =
    probe !== null &&
    !blocked &&
    CONNECTOR_NAME.test(name) &&
    (!needsSecret || (secret.text !== "" && problemOfDraft(secret) === null));
  const title = probe?.server?.title || probe?.server?.name || probe?.host || "";

  return (
    <div className="space-y-4 text-sm" data-testid="custom-server">
      <p className="text-ink-muted">{t("assistants.mcp.custom.intro")}</p>
      <form
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          void check();
        }}
      >
        <Input
          className="w-full"
          aria-label={t("assistants.mcp.custom.urlLabel")}
          placeholder="https://mcp.example.com/mcp"
          value={url}
          onChange={(event) => {
            setUrl(event.target.value);
            setProbe(null);
          }}
        />
        <Button type="submit" disabled={busy || !url.trim().startsWith("https://")}>
          {t("assistants.mcp.custom.check")}
        </Button>
      </form>
      {probe && (
        <section className="space-y-2 rounded border border-line p-3" data-testid="custom-server-preview">
          <div className="flex items-center gap-3">
            <div className="min-w-0 flex-1">
              <p className="font-medium text-ink" data-verbatim>
                {title}
              </p>
              <p className="text-xs text-ink-muted" data-verbatim>
                {probe.host}
              </p>
            </div>
            <Badge tone="neutral">{t(AUTH_LABEL[probe.auth])}</Badge>
          </div>
          {probe.tools && probe.tools.length > 0 ? (
            <p className="text-xs text-ink-muted">
              {t("assistants.mcp.custom.tools", {
                count: probe.tool_count ?? probe.tools.length,
                list: probe.tools
                  .slice(0, 8)
                  .map((tool) => tool.name)
                  .join(", "),
              })}
            </p>
          ) : (
            <p className="text-xs text-ink-muted">{t("assistants.mcp.custom.toolsLater")}</p>
          )}
          {blocked && <ErrorNote>{probe.per_person_sign_in_reason ?? t("assistants.mcp.custom.noSignIn")}</ErrorNote>}
        </section>
      )}
      {probe && !blocked && (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            void install();
          }}
        >
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">{t("assistants.mcp.custom.name")}</span>
            <Input className="w-full" value={name} onChange={(event) => setName(event.target.value)} />
          </label>
          {needsSecret && <SecretField field="token" draft={secret} onChange={setSecret} />}
          {probe.auth === "oauth" && <p className="text-xs text-ink-muted">{t("assistants.mcp.custom.perPerson")}</p>}
          <fieldset className="space-y-1">
            <legend className="text-xs text-ink-muted">{t("assistants.mcp.custom.availableTo")}</legend>
            <label className="flex items-center gap-2">
              <input
                type="radio"
                name="custom-availability"
                checked={availability === "selected_projects"}
                onChange={() => setAvailability("selected_projects")}
              />
              {t("assistants.mcp.custom.selected")}
            </label>
            <label className="flex items-center gap-2">
              <input
                type="radio"
                name="custom-availability"
                checked={availability === "all_projects"}
                onChange={() => setAvailability("all_projects")}
              />
              {t("assistants.mcp.custom.every")}
            </label>
          </fieldset>
          <div className="flex gap-2">
            <Button type="submit" tone="accent" disabled={busy || !ready}>
              {t("assistants.mcp.custom.install")}
            </Button>
            <Button onClick={onDone}>{t("assistants.mcp.custom.cancel")}</Button>
          </div>
        </form>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

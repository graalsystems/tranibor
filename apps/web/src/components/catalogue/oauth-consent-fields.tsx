// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { rich } from "@/components/assistants/rich";
import { Alert, Code, Disclosure, Input } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { tl, useMessages, type MessageKey } from "@/lib/i18n";
import type { McpCatalogueUserConsent, McpServerProbe } from "@/lib/types";

/**
 * How each person signs in to an OAuth MCP server (ADR 0135 point 6, ADR 0261): the platform
 * discovers the server's authorization server and registers itself there when it can; an
 * administrator registers a client by hand otherwise ("Advanced"). The organisation holds no
 * credential of the server's: each person connects their own account once it is installed.
 */
export type ConsentDraft = {
  /** `discover`: the platform registers itself at install; `manual`: the fields below. */
  mode: "discover" | "manual";
  authorization_endpoint: string;
  token_endpoint: string;
  client_id: string;
  client_secret: string;
  scopes: string;
  revocation_endpoint: string;
};

export const EMPTY_CONSENT: ConsentDraft = {
  mode: "discover",
  authorization_endpoint: "",
  token_endpoint: "",
  client_id: "",
  client_secret: "",
  scopes: "",
  revocation_endpoint: "",
};

/** Why the draft cannot be installed yet, or null. */
export function problemOfConsent(draft: ConsentDraft): string | null {
  if (draft.mode === "discover") return null;
  if (
    !draft.authorization_endpoint ||
    !draft.token_endpoint ||
    !draft.client_id
  ) {
    return tl("assistants.mcp.oauth.missing");
  }
  return null;
}

/** The `user_consent` of a draft typed by hand. */
export function consentOfDraft(
  draft: ConsentDraft,
  resource?: string | null,
): McpCatalogueUserConsent {
  return {
    authorization_endpoint: draft.authorization_endpoint.trim(),
    token_endpoint: draft.token_endpoint.trim(),
    client_id: draft.client_id.trim(),
    ...(draft.client_secret ? { client_secret: draft.client_secret } : {}),
    scopes: draft.scopes.split(/\s+/).filter(Boolean),
    ...(draft.revocation_endpoint.trim()
      ? { revocation_endpoint: draft.revocation_endpoint.trim() }
      : {}),
    ...(resource ? { resource } : {}),
  };
}

type Line = { key: MessageKey; values?: Record<string, string> };

/**
 * What a probe tells the administrator: the sentence to show, whether the client must be typed by
 * hand, and why nobody can sign in when nobody can (a sentence of the server's, or a key).
 */
export function readProbe(probe: McpServerProbe | undefined): {
  line: Line | null;
  manual: boolean;
  blocked: string | Line | null;
} {
  const oauth = probe?.oauth;
  if (!probe)
    return {
      line: { key: "assistants.mcp.oauth.looking" },
      manual: false,
      blocked: null,
    };
  if (!probe.per_person_sign_in) {
    return {
      line: null,
      manual: false,
      blocked: probe.per_person_sign_in_reason ?? {
        key: "assistants.mcp.oauth.noDeployment",
      },
    };
  }
  if (!oauth)
    return {
      line: { key: "assistants.mcp.oauth.noMetadata" },
      manual: true,
      blocked: null,
    };
  if (oauth.problem) return { line: null, manual: false, blocked: oauth.problem };
  const server = { server: oauth.authorization_server };
  if (oauth.dynamic_registration) {
    return {
      line: { key: "assistants.mcp.oauth.registers", values: server },
      manual: false,
      blocked: null,
    };
  }
  return {
    line: { key: "assistants.mcp.oauth.byHand", values: server },
    manual: true,
    blocked: null,
  };
}

/** The draft, prefilled with what the probe discovered (the endpoints, the scopes), switched to manual. */
export function prefilled(
  draft: ConsentDraft,
  probe: McpServerProbe | undefined,
): ConsentDraft {
  const oauth = probe?.oauth;
  return {
    ...draft,
    mode: "manual",
    authorization_endpoint:
      draft.authorization_endpoint || oauth?.authorization_endpoint || "",
    token_endpoint: draft.token_endpoint || oauth?.token_endpoint || "",
    revocation_endpoint:
      draft.revocation_endpoint || oauth?.revocation_endpoint || "",
    scopes: draft.scopes || (oauth?.scopes ?? []).join(" "),
  };
}

type Field = Exclude<keyof ConsentDraft, "mode">;

const FIELDS: Array<{ key: Field; label: MessageKey; secret?: true }> = [
  {
    key: "authorization_endpoint",
    label: "assistants.mcp.oauth.authorizationEndpoint",
  },
  { key: "token_endpoint", label: "assistants.mcp.oauth.tokenEndpoint" },
  { key: "client_id", label: "assistants.mcp.oauth.clientId" },
  {
    key: "client_secret",
    label: "assistants.mcp.oauth.clientSecret",
    secret: true,
  },
  { key: "scopes", label: "assistants.mcp.oauth.scopes" },
  {
    key: "revocation_endpoint",
    label: "assistants.mcp.oauth.revocationEndpoint",
  },
];

export function OAuthConsentFields({
  org,
  url,
  draft,
  onChange,
}: {
  org: string;
  url: string;
  draft: ConsentDraft;
  onChange: (draft: ConsentDraft) => void;
}) {
  const { t } = useMessages();
  const probe = useQuery({
    queryKey: ["mcp-server-probe", org, url],
    queryFn: () => api.probeMcpServer(org, { url }),
    retry: false,
    staleTime: 60_000,
  });
  const egress = probe.error instanceof ApiError && probe.error.status === 409;
  const read = readProbe(probe.data);
  const manual = draft.mode === "manual" || read.manual;
  const blocked =
    read.blocked == null
      ? null
      : typeof read.blocked === "string"
        ? read.blocked
        : t(read.blocked.key, read.blocked.values);
  return (
    <div className="space-y-2" data-testid="oauth-consent">
      <p className="font-medium">{t("assistants.mcp.oauth.title")}</p>
      <p className="text-xs text-ink-muted">{t("assistants.mcp.oauth.intro")}</p>
      {probe.isError && !egress && (
        <p className="text-xs text-ink-muted">
          {t("assistants.mcp.oauth.unreadable", {
            message: probe.error.message,
          })}
        </p>
      )}
      {egress && (
        <p className="text-xs text-ink-muted">
          {t("assistants.mcp.oauth.egress")}
        </p>
      )}
      {blocked ? (
        <Alert tone="warn" title={t("assistants.mcp.oauth.blockedTitle")}>
          {blocked}
        </Alert>
      ) : (
        read.line && (
          <p className="text-xs">{t(read.line.key, read.line.values)}</p>
        )
      )}
      <Disclosure
        title={t("assistants.mcp.oauth.advanced")}
        summary={
          manual
            ? t("assistants.mcp.oauth.summaryManual")
            : t("assistants.mcp.oauth.summaryAuto")
        }
        open={manual || undefined}
        onToggle={(open) => {
          if (open && draft.mode === "discover")
            onChange(prefilled(draft, probe.data));
          if (!open && !read.manual) onChange({ ...draft, mode: "discover" });
        }}
      >
        {probe.data?.oauth && (
          <p className="text-xs text-ink-muted">
            {rich(t("assistants.mcp.oauth.redirect"), {
              uri: <Code>{probe.data.oauth.redirect_uri}</Code>,
            })}
          </p>
        )}
        {FIELDS.map(({ key, label, secret }) => (
          <label key={key} className="block space-y-1">
            <span className="text-xs text-ink-muted">{t(label)}</span>
            <Input
              className="w-full font-mono"
              type={secret ? "password" : "text"}
              autoComplete={secret ? "new-password" : "off"}
              value={draft[key]}
              onChange={(event) =>
                onChange({
                  ...prefilled(draft, probe.data),
                  [key]: event.target.value,
                })
              }
            />
          </label>
        ))}
      </Disclosure>
    </div>
  );
}

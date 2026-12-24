// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  Alert,
  Button,
  Card,
  Code,
  ErrorNote,
  Tabs,
  Select,
  tabClasses,
} from "@/components/ui";
import { api, orgSlug, qualifyNow } from "@/lib/api";
import { shortDate } from "@/lib/format";
import {
  A2A_ENTRY,
  CLIENTS,
  type ClientId,
  callsFromLabel,
  clientAuthLabel,
  clientLabel,
  clientOAuth,
  clientStatusLabel,
  clientState,
  extrait,
  PLACEHOLDER,
  gateUrl,
  origineDe,
} from "@/lib/integrations";
import type { ApiTokenCreated } from "@/lib/types";
import { useMessages } from "@/lib/i18n";
import { useHydrated } from "@/lib/use-hydrated";
import { rich } from "@/components/assistants/rich";
import { CliDownload } from "./cli-download";

const DUREES = [7, 30, 90] as const;

/**
 * The Integrations page (ADR 0030): how to plug IN your agent (Claude Code, Claude Desktop,
 * Cursor, VS Code…) into the MCP door, with a token minted for that client, and the finding that it
 * did connect.
 *
 * In a project (`projet` set), the door is the project's and the token is bound to it.
 *
 * When the door accepts the IdP's tokens and the deployment names the registered client,
 * single sign-on comes first: nothing to paste, nothing to expire.
 * The token is still offered, one click further.
 */
export function IntegrationsPanel({
  client,
  projet,
  base,
}: {
  client: ClientId;
  projet?: string;
  base: string;
}) {
  const { t } = useMessages();
  const scope = projet ? qualifyNow(projet) : undefined;
  const infos = useQuery({
    queryKey: ["integrations"],
    queryFn: () => api.integrations(),
    staleTime: Infinity,
  });
  const url = infos.data ? gateUrl(infos.data.mcp_url, scope) : "…";
  const [ecriture, setEcriture] = useState(false);
  const [duree, setDuree] = useState<(typeof DUREES)[number]>(30);
  const [frappe, setFrappe] = useState<ApiTokenCreated | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [parJeton, setParJeton] = useState(false);
  const oauth = infos.data?.oauth;
  const generique = CLIENTS.find((c) => c.id === client) ?? CLIENTS[0]!;
  // Single sign-on first, when the IdP has a client for this one; the token on request.
  const sso = clientOAuth(client, oauth) !== null && !parJeton;
  const info = sso ? clientState(generique, url, oauth) : generique;
  const code = extrait(
    client,
    url,
    frappe?.token ?? PLACEHOLDER,
    sso ? oauth : null,
  );
  const withMcpToken = info.auth === "MCP token";
  const alsoByToken =
    clientOAuth(client, oauth) !== null && generique.auth === "MCP token";

  async function frapper() {
    setErreur(null);
    try {
      const cree = await api.createToken({
        name: clientLabel(info.id),
        scopes: [ecriture ? "mcp:write" : "mcp:read"],
        project: scope ?? null,
        expires_in_days: duree,
      });
      setFrappe(cree);
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("assistants.panel.tokenRefused"),
      );
    }
  }

  return (
    <div className="space-y-6">
      <ClientTabs client={client} base={base} />

      {erreur && <ErrorNote>{erreur}</ErrorNote>}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card
          title={t("assistants.panel.connect", {
            client: clientLabel(info.id),
          })}
          className="lg:col-span-2"
        >
          <p className="text-sm text-ink-muted">
            {scope
              ? rich(t("assistants.panel.projectDoor"), {
                  scope: <Code>{scope}</Code>,
                })
              : t("assistants.panel.orgDoor")}
          </p>
          <p className="mt-2 break-all text-sm">
            {rich(t("assistants.panel.mcpUrl"), {
              url: <Code data-testid="mcp-url">{url}</Code>,
            })}
          </p>

          {code ? (
            <div className="mt-4 space-y-2">
              <p className="text-xs text-ink-muted">
                {t("assistants.panel.pasteInto", { where: code.where })}
              </p>
              <Extrait code={code.code} />
            </div>
          ) : clientOAuth(client, oauth) ? (
            <Alert
              tone="warn"
              title={t("assistants.panel.unreachableTitle")}
              className="mt-4"
            >
              {rich(
                t("assistants.panel.unreachableSso", {
                  client: clientLabel(info.id),
                }),
                { path: <Code>/mcp</Code> },
              )}
            </Alert>
          ) : (
            <Alert
              tone="warn"
              title={t("assistants.panel.unreachableTitle")}
              className="mt-4"
            >
              {rich(
                t("assistants.panel.unreachableOAuth", {
                  client: clientLabel(info.id),
                }),
                { path: <Code>/mcp</Code> },
              )}
            </Alert>
          )}
          {alsoByToken && (
            <p className="mt-3 text-xs text-ink-muted">
              {sso ? (
                <>
                  {t("assistants.panel.ssoNote")}{" "}
                  <button
                    type="button"
                    className="underline"
                    onClick={() => setParJeton(true)}
                  >
                    {t("assistants.panel.useToken")}
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  className="underline"
                  onClick={() => setParJeton(false)}
                >
                  {t("assistants.panel.useSso")}
                </button>
              )}
            </p>
          )}
        </Card>

        {withMcpToken && (
          <Card title={t("assistants.panel.tokenTitle")}>
            {frappe ? (
              <div className="space-y-3 text-sm">
                <p>
                  {rich(
                    t("assistants.panel.tokenShown", {
                      details: `${(frappe.scopes ?? []).join(", ")}${frappe.project ? `, ${frappe.project}` : ""}`,
                    }),
                    { name: <strong>{frappe.name}</strong> },
                  )}
                </p>
                <TokenState id={frappe.id} />
              </div>
            ) : (
              <div className="space-y-3 text-sm">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={ecriture}
                    onChange={(e) => setEcriture(e.target.checked)}
                  />
                  <span>{t("assistants.panel.canWrite")}</span>
                </label>
                <label className="flex items-center gap-2">
                  <span className="text-ink-muted">
                    {t("assistants.panel.expiresIn")}
                  </span>
                  <Select
                    aria-label={t("assistants.panel.expiresIn")}
                    value={duree}
                    onChange={(e) =>
                      setDuree(
                        Number(e.target.value) as (typeof DUREES)[number],
                      )
                    }
                    className="w-auto"
                  >
                    {DUREES.map((days) => (
                      <option key={days} value={days}>
                        {t("assistants.panel.days", { days })}
                      </option>
                    ))}
                  </Select>
                </label>
                <Button tone="accent" onClick={() => void frapper()}>
                  {t("assistants.panel.createToken")}
                </Button>
                <p className="text-xs text-ink-muted">
                  {rich(
                    t("assistants.panel.tokenNote", {
                      client: clientLabel(info.id),
                    }),
                    {
                      agents: (
                        <Link href="/agents">
                          {t("assistants.panel.agents")}
                        </Link>
                      ),
                      tokens: (
                        <Link href="/account#tokens">
                          {t("assistants.panel.myTokens")}
                        </Link>
                      ),
                    },
                  )}
                </p>
              </div>
            )}
          </Card>
        )}
      </div>

      {client === "cli" && (
        <CliDownload
          origin={
            infos.data
              ? origineDe(infos.data.mcp_url)
              : typeof window !== "undefined"
                ? window.location.origin
                : ""
          }
          version={infos.data?.version}
          org={orgSlug()}
        />
      )}

      <Card title={t("assistants.panel.capabilitiesTitle")}>
        <div className="overflow-x-auto">
          <table aria-label={t("assistants.panel.capabilities")}>
            <thead>
              <tr>
                <th>{t("assistants.panel.client")}</th>
                <th>{t("assistants.panel.callsFrom")}</th>
                <th>{t("assistants.panel.signsIn")}</th>
                <th>{t("assistants.panel.hereNow")}</th>
              </tr>
            </thead>
            <tbody>
              {CLIENTS.map((c) => clientState(c, url, oauth)).map((c) => (
                <tr key={c.id}>
                  <td>{clientLabel(c.id)}</td>
                  <td className="text-xs">{callsFromLabel(c.calls_from)}</td>
                  <td className="text-xs">{clientAuthLabel(c.auth)}</td>
                  <td className="text-xs">{clientStatusLabel(c.status)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title={t("assistants.panel.troubleTitle")}>
        <ul className="space-y-2 text-sm">
          <li>
            {rich(t("assistants.panel.trouble401"), {
              code: <strong>401</strong>,
              scope: <strong>403 insufficient_scope</strong>,
            })}
          </li>
          <li>
            {rich(t("assistants.panel.trouble404"), {
              title: <strong>{t("assistants.panel.trouble404Title")}</strong>,
              path: <Code>/mcp</Code>,
            })}
          </li>
          <li>
            {rich(t("assistants.panel.troubleHttp"), {
              title: <strong>{t("assistants.panel.troubleHttpTitle")}</strong>,
              flag: <Code>--allow-http</Code>,
            })}
          </li>
          <li>
            {rich(t("assistants.panel.troubleHost"), {
              title: <strong>{t("assistants.panel.troubleHostTitle")}</strong>,
            })}
          </li>
          <li>
            {rich(t("assistants.panel.troubleTool"), {
              title: <strong>{t("assistants.panel.troubleToolTitle")}</strong>,
            })}
          </li>
        </ul>
      </Card>
    </div>
  );
}

/**
 * The row of clients, and the A2A entry after them (S62-11): an application or another agent is not
 * an MCP client, so it has a page of its own rather than a row of the capability table.
 */
export function ClientTabs({ client, base }: { client: string; base: string }) {
  const { t } = useMessages();
  return (
    <Tabs aria-label={t("assistants.panel.clients")}>
      {[...CLIENTS, A2A_ENTRY].map((c) => {
        const href = `${base}/${c.id}`;
        const active = c.id === client;
        return (
          <Link
            key={c.id}
            href={href}
            aria-current={active ? "page" : undefined}
            className={tabClasses(active)}
          >
            {clientLabel(c.id)}
          </Link>
        );
      })}
    </Tabs>
  );
}

/** A block to copy. Without `navigator.clipboard` (a page over HTTP), the text stays selectable. */
export function Extrait({
  code,
  testId = "snippet",
}: {
  code: string;
  testId?: string;
}) {
  const { t } = useMessages();
  const [copie, setCopie] = useState(false);
  const hydrated = useHydrated();
  const pressePapier = hydrated ? navigator.clipboard : undefined;
  return (
    <div className="relative">
      {/* Lines wrap rather than scroll: a block that scrolls would have to be
              reachable by keyboard (axe), and the copy keeps the exact text. */}
      <pre
        className="whitespace-pre-wrap break-all bg-surface-sunken p-3 text-xs"
        data-testid={testId}
      >
        <code>{code}</code>
      </pre>
      {pressePapier && (
        <div className="absolute right-2 top-2">
          <Button
            size="sm"
            onClick={() => {
              void pressePapier.writeText(code).then(() => setCopie(true));
            }}
          >
            {copie
              ? t("assistants.common.copied")
              : t("assistants.common.copy")}
          </Button>
        </div>
      )}
    </div>
  );
}

/** "Connected": the token's last use, re-read every three seconds until there is one. */
function TokenState({ id }: { id: string }) {
  const { t } = useMessages();
  const tokens = useQuery({
    // The server finds the one token by its id: it may be on any page of the person's tokens.
    queryKey: ["tokens", "id", id],
    queryFn: () => api.myTokens({ id, limit: 1 }),
    refetchInterval: (query) =>
      query.state.data?.items[0]?.last_used_at ? false : 3000,
  });
  const usedToken = tokens.data?.items[0];
  if (!usedToken?.last_used_at) {
    return (
      <p className="text-xs text-ink-muted" data-testid="connection-status">
        {t("assistants.panel.waiting")}
      </p>
    );
  }
  return (
    <p className="text-xs" data-testid="connection-status">
      {t("assistants.panel.connected", {
        when: shortDate(usedToken.last_used_at),
      })}
      {usedToken.last_client
        ? t("assistants.panel.from", { client: usedToken.last_client })
        : ""}
    </p>
  );
}

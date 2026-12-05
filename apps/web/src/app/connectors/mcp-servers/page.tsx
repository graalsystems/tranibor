// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  CatalogueCard,
  CatalogueGrid,
} from "@/components/catalogue/catalogue-grid";
import { CataloguePurpose } from "@/components/catalogue/catalogue-purpose";
import { CatalogueFacets } from "@/components/catalogue/facets";
import { EnablementDrawer } from "@/components/catalogue/enablement-drawer";
import { InstallDrawer } from "@/components/catalogue/install-drawer";
import { CustomServerForm } from "@/components/catalogue/custom-server";
import {
  consentOfDraft,
  EMPTY_CONSENT,
  OAuthConsentFields,
  problemOfConsent,
  type ConsentDraft,
} from "@/components/catalogue/oauth-consent-fields";
import { VendorLogo } from "@/components/catalogue/vendor-logo";
import { discoverySummary } from "@/lib/discovery";
import {
  egressFlag,
  useEgressGuard,
} from "@/components/egress/egress-provider";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import {
  bodyOfDrafts,
  EMPTY_DRAFT,
  problemOfDraft,
  SecretField,
  type SecretDraft,
} from "@/components/secret-field";
import {
  Alert,
  Badge,
  Button,
  ReadState,
  ErrorNote,
  Input,
} from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import {
  categoriesOf,
  NO_FILTERS,
  projectsLabel,
  stars,
  type CatalogueFilters,
} from "@/lib/catalogue";
import { someOf } from "@/lib/format";
import {
  authLabel,
  filterMcpEntries,
  hostOf,
  routesOf,
  signsInPerPerson,
  whyNotInstallable,
} from "@/lib/mcp-catalogue";
import { SERVER_PATTERN } from "@/lib/mcp-gateway";
import { useSession } from "@/lib/session";
import type { ConnectorEnablement, McpCatalogueEntry } from "@/lib/types";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { rich } from "@/components/assistants/rich";

const TOGGLES: { key: string; label: MessageKey }[] = [
  { key: "official", label: "assistants.mcp.toggleOfficial" },
  { key: "installable", label: "assistants.mcp.toggleInstallable" },
];

/**
 * The catalogue of well-known MCP servers (ADR 0065). An entry is an offer: installing one declares
 * an ordinary MCP connector — the secret by reference, its tools born closed — and only the
 * organisation's administrator can. A server that needs OAuth or runs as a local process is listed,
 * with the reason it cannot be installed from here.
 */
export default function McpCataloguePage() {
  const { t } = useMessages();
  const { org } = useSession();
  const catalogue = useQuery({
    queryKey: ["mcp-catalogue", org],
    queryFn: () => api.mcpCatalogue(org),
  });
  const [filters, setFilters] = useState<CatalogueFilters>(NO_FILTERS);
  const [installing, setInstalling] = useState<McpCatalogueEntry | null>(null);
  const [addingCustom, setAddingCustom] = useState(false);
  const [enabling, setEnabling] = useState<{
    enablement: ConnectorEnablement;
    projects: string[];
  } | null>(null);
  const entries = catalogue.data?.entries ?? [];
  const shown = filterMcpEntries(entries, filters);
  return (
    <div className="space-y-5">
      <OrgPageHeader
        title={t("assistants.mcp.title")}
        actions={
          // The administrator installs; a member sees the library only (the API decides, ADR 0074).
          entries.some((entry) => entry.can.install) ? (
            <Button tone="accent" onClick={() => setAddingCustom(true)}>
              {t("assistants.mcp.custom.add")}
            </Button>
          ) : null
        }
      />
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("assistants.mcp.intro")}
        {entries.some((entry) => entry.can.install) && (
          <>
            {" "}
            {rich(t("assistants.mcp.governed"), {
              link: (
                <Link href="/connectors/installed" className="underline">
                  {t("assistants.mcp.governedLink")}
                </Link>
              ),
            })}
          </>
        )}
      </p>
      <CataloguePurpose kind="mcp-servers" />
      {catalogue.data && (
        <p className="text-xs text-ink-muted" data-testid="catalogue-version">
          {catalogue.data.meta.origin === "feed" &&
          catalogue.data.meta.fetched_at
            ? t("assistants.mcp.versionFromFeed", {
                version: catalogue.data.meta.catalogue_version,
                date: catalogue.data.meta.generated_at.slice(0, 10),
                fetched: catalogue.data.meta.fetched_at.slice(0, 10),
              })
            : t("assistants.mcp.version", {
                version: catalogue.data.meta.catalogue_version,
                date: catalogue.data.meta.generated_at.slice(0, 10),
              })}
        </p>
      )}
      <ReadState lecture={catalogue} quoi={t("assistants.library.reading")} />
      {catalogue.data && (
        <>
          <CatalogueFacets
            filters={filters}
            onChange={setFilters}
            categories={categoriesOf(entries)}
            toggles={TOGGLES.map((toggle) => ({
              key: toggle.key,
              label: t(toggle.label),
            }))}
            shown={shown.length}
            total={entries.length}
            noun={t("assistants.mcp.noun")}
          />
          <CatalogueGrid
            items={shown}
            keyOf={(entry) => entry.id}
            empty={t("assistants.library.loosen")}
            render={(entry) => (
              <Entry
                org={org}
                entry={entry}
                onInstall={() => setInstalling(entry)}
                onProjects={(enablement) =>
                  setEnabling({
                    enablement,
                    projects: entry.can.enable_projects,
                  })
                }
              />
            )}
          />
        </>
      )}
      {enabling && (
        <EnablementDrawer
          org={org}
          enablement={enabling.enablement}
          projects={enabling.projects}
          onClose={() => setEnabling(null)}
        />
      )}
      {addingCustom && (
        <InstallDrawer
          title={t("assistants.mcp.custom.title")}
          verb=""
          onClose={() => setAddingCustom(false)}
        >
          <CustomServerForm org={org} onDone={() => setAddingCustom(false)} />
        </InstallDrawer>
      )}
      {installing && (
        <InstallDrawer
          title={installing.title}
          onClose={() => setInstalling(null)}
        >
          <InstallForm
            org={org}
            entry={installing}
            onDone={() => setInstalling(null)}
          />
        </InstallDrawer>
      )}
    </div>
  );
}

function Entry({
  org,
  entry,
  onInstall,
  onProjects,
}: {
  org: string;
  entry: McpCatalogueEntry;
  onInstall: () => void;
  onProjects: (enablement: ConnectorEnablement) => void;
}) {
  const { t } = useMessages();
  // The server decides what the caller may do and says why not (ADR 0074); the entry's own limits
  // (OAuth, local process) come second.
  const why = entry.can.install
    ? whyNotInstallable(entry)
    : (entry.cannot_reason ?? whyNotInstallable(entry));
  const selected = (entry.enablement ?? []).filter(
    (item) => item.availability === "selected_projects",
  );
  const host = hostOf(entry);
  const routes = routesOf(entry);
  return (
    <CatalogueCard
      id={entry.id}
      title={entry.title}
      publisher={entry.publisher}
      description={entry.description}
      logo={<VendorLogo name={entry.title} src={entry.icon_url} />}
      badges={
        <>
          {entry.official && (
            <Badge tone="ok">{t("assistants.mcp.official")}</Badge>
          )}
          {entry.origin === "site" && (
            <Badge tone="accent">{t("assistants.mcp.yourOrg")}</Badge>
          )}
          {entry.reference && (
            <Badge tone="neutral">{t("assistants.mcp.reference")}</Badge>
          )}
          <Badge tone="neutral">
            {entry.transport === "remote"
              ? t("assistants.mcp.hosted")
              : t("assistants.mcp.local")}
          </Badge>
          <Badge tone="neutral">
            {signsInPerPerson(entry)
              ? t("assistants.mcp.perPerson")
              : authLabel(entry.auth)}
          </Badge>
          {routes.length === 1 && routes[0] === "gateway" && (
            <Badge tone="accent">{t("assistants.mcp.gateway")}</Badge>
          )}
          {entry.state === "installed" && (
            <Badge tone="ok">{t("assistants.library.installed")}</Badge>
          )}
          {entry.state === "update" && (
            <Badge tone="warn">{t("assistants.mcp.update")}</Badge>
          )}
        </>
      }
      facts={
        <>
          {entry.stars != null && (
            <p>
              <span aria-hidden>★</span>{" "}
              {t("assistants.mcp.stars", {
                stars: stars(entry.stars),
                date: entry.stars_as_of ?? "",
              })}
            </p>
          )}
          {entry.licence && (
            <p>{t("assistants.mcp.licence", { licence: entry.licence })}</p>
          )}
          {entry.reference && <p>{t("assistants.mcp.unnecessary")}</p>}
          {host && entry.egress === "open" && (
            <p>{t("assistants.mcp.hostOpen", { host })}</p>
          )}
          {host && entry.egress === "undeclared" && (
            <p className="text-waiting-ink">
              {t("assistants.mcp.hostUndeclared", { host })}
            </p>
          )}
          {(entry.enablement ?? []).map((item) => (
            <p
              key={item.connector}
              data-testid={`enablement-${item.connector}`}
            >
              {rich(
                t("assistants.library.installedAs", { where: where(item, t) }),
                {
                  connector: <strong data-verbatim>{item.connector}</strong>,
                },
              )}
            </p>
          ))}
        </>
      }
      footer={
        <>
          <Button
            tone="accent"
            size="sm"
            disabled={!entry.can.install || why !== null}
            aria-describedby={why ? `why-${entry.id}` : undefined}
            onClick={onInstall}
          >
            {entry.state === "installed"
              ? t("assistants.mcp.installAgain")
              : t("assistants.library.install")}
          </Button>
          {/* Each person connects their own account to a server installed for per-person sign-in (ADR 0261). */}
          {signsInPerPerson(entry) &&
            routes.includes("direct") &&
            (entry.installed_as ?? []).map((name, _, all) => (
              <Link
                key={`connect-${name}`}
                href={`/me/connected-accounts/${encodeURIComponent(name)}/connect?org=${encodeURIComponent(org)}`}
                className="text-sm underline"
                data-testid={`connect-${name}`}
              >
                {all.length > 1
                  ? t("assistants.mcp.connectNamed", { name })
                  : t("assistants.mcp.connect")}
              </Link>
            ))}
          {entry.can.enable_projects.length > 0 &&
            selected.map((item) => (
              <Button
                key={item.connector}
                size="sm"
                onClick={() => onProjects(item)}
              >
                {projectsLabel(item.connector, selected.length)}
              </Button>
            ))}
          {why && (
            <p id={`why-${entry.id}`} className="text-xs text-ink-muted">
              {why}
            </p>
          )}
        </>
      }
    />
  );
}

/** Where an installed server is on, as the caller sees it. */
function where(item: ConnectorEnablement, t: Translate): string {
  if (item.availability === "all_projects")
    return t("assistants.library.onEvery");
  if (item.enabled_projects.length === 0) return t("assistants.library.onNone");
  return t("assistants.library.onIn", {
    projects: someOf(item.enabled_projects),
  });
}

/** The install body's secret: a typed value to seal, or a reference; never both, never an empty field. */
function secretBody(draft: SecretDraft): {
  secret_refs: Record<string, string>;
  secret_values?: Record<string, string>;
} {
  const { secret_values, secret_refs } = bodyOfDrafts({ token: draft });
  return Object.keys(secret_values).length
    ? { secret_refs, secret_values }
    : { secret_refs };
}

/** The name, the secret (typed and sealed, or by reference), then the install and the first discovery, then the
 * connector's page. The token is the organisation's: typed here and sealed by the platform (ADR 0058), never an
 * operator's errand — a reference stays possible for one who keeps it in a vault (S39-06e). */
function InstallForm({
  org,
  entry,
  onDone,
}: {
  org: string;
  entry: McpCatalogueEntry;
  onDone: () => void;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const routes = routesOf(entry);
  const [route, setRoute] = useState<"direct" | "gateway">(
    routes.includes("direct") ? "direct" : "gateway",
  );
  const viaGateway = route === "gateway";
  // An OAuth server installed directly: each person signs in, the organisation holds no credential (ADR 0261).
  const perPerson =
    signsInPerPerson(entry) && !viaGateway && Boolean(entry.remote);
  const needsSecret = entry.auth !== "none" && !viaGateway && !perPerson;
  const [consent, setConsent] = useState<ConsentDraft>(EMPTY_CONSENT);
  const [name, setName] = useState(entry.id);
  const [gatewayServer, setGatewayServer] = useState(entry.id);
  const [secret, setSecret] = useState<SecretDraft>(EMPTY_DRAFT);
  // Available is not enabled (ADR 0065, 0074): the console proposes selected projects.
  const [availability, setAvailability] = useState<
    "selected_projects" | "all_projects"
  >("selected_projects");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const guard = useEgressGuard();
  const host = hostOf(entry);
  const unreadable = !viaGateway && problemOfDraft(secret) !== null;
  const serverInvalid = viaGateway && !SERVER_PATTERN.test(gatewayServer);
  async function install() {
    setError(null);
    setBusy(true);
    let created = name;
    const gesture = {
      gesture: t("assistants.mcp.gesture", { id: entry.id }),
      origin: `mcp-catalogue:${entry.id}`,
      reason: t("assistants.mcp.reason", { id: entry.id }),
    };
    try {
      const url = entry.remote?.url ?? "";
      // The sign-in each person will use: a client typed by hand, or the platform registered at the server's
      // authorization server now (its host, and the server's, asked for like any egress).
      const userConsent = !perPerson
        ? null
        : consent.mode === "manual"
          ? consentOfDraft(consent, url)
          : await guard(
              (allow) =>
                api.registerMcpOAuthClient(org, { url, ...egressFlag(allow) }),
              gesture,
            );
      const connector = await guard(
        (allow) =>
          api.installMcpCatalogueEntry(org, entry.id, {
            name,
            ...(viaGateway
              ? { route: "gateway" as const, gateway_server: gatewayServer }
              : userConsent
                ? { route: "direct" as const, user_consent: userConsent }
                : needsSecret
                  ? secretBody(secret)
                  : { secret_refs: {} }),
            availability,
            ...egressFlag(allow),
          }),
        gesture,
      );
      created = connector.name;
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.catalogue.enablementRefused"),
      );
      setBusy(false);
      return;
    }
    await client.invalidateQueries({ queryKey: ["org-connectors", org] });
    await client.invalidateQueries({ queryKey: ["mcp-catalogue", org] });
    // The tools are asked for right away; a server that does not answer yet leaves the connector in
    // place, its page says why and offers the discovery again.
    let summary = "";
    try {
      summary = discoverySummary(
        await api.discoverConnectorOperations(org, created),
      );
    } catch (cause) {
      summary =
        cause instanceof Error
          ? t("assistants.mcp.discoveryFailed", { message: cause.message })
          : t("assistants.mcp.discoveryFailedPlain");
    }
    onDone();
    router.push(
      `/connectors/installed/${encodeURIComponent(created)}?discovery=${encodeURIComponent(summary)}`,
    );
  }
  return (
    <form
      className="space-y-4 text-sm"
      onSubmit={(event) => {
        event.preventDefault();
        void install();
      }}
    >
      {entry.procedure && (
        <div
          className="flex flex-wrap items-center gap-2"
          data-testid="install-procedure"
        >
          <ProcedurePanel
            target="connector:mcp/mcp"
            procedure={entry.procedure}
            autoOpen={false}
            inline
          />
        </div>
      )}
      <p className="text-ink-muted" data-verbatim>
        {entry.description}
      </p>
      {entry.remote && !viaGateway && (
        <p className="text-xs text-ink-muted">
          {rich(t("assistants.mcp.server"), {
            url: <code>{entry.remote.url}</code>,
          })}
        </p>
      )}
      {host && !viaGateway && entry.egress === "undeclared" && (
        <Alert tone="warn" title={t("assistants.mcp.hostTitle")}>
          {rich(t("assistants.mcp.hostAlert"), { host: <code>{host}</code> })}
        </Alert>
      )}
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("assistants.mcp.name")}
        </span>
        <Input
          className="w-full"
          value={name}
          pattern="^[a-z][a-z0-9-]{1,62}$"
          onChange={(event) => setName(event.target.value)}
        />
      </label>
      {routes.length > 1 && (
        <fieldset className="space-y-1">
          <legend className="text-xs text-ink-muted">
            {t("assistants.mcp.route")}
          </legend>
          <label className="flex items-center gap-2">
            <input
              type="radio"
              name="route"
              checked={route === "direct"}
              onChange={() => setRoute("direct")}
            />
            {t("assistants.mcp.direct")}
          </label>
          <label className="flex items-center gap-2">
            <input
              type="radio"
              name="route"
              checked={route === "gateway"}
              onChange={() => setRoute("gateway")}
            />
            {t("assistants.mcp.viaGateway")}
          </label>
        </fieldset>
      )}
      {viaGateway && (
        <div className="space-y-1">
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("assistants.mcp.gatewayName")}
            </span>
            <Input
              className="w-full"
              value={gatewayServer}
              aria-invalid={serverInvalid}
              onChange={(event) => setGatewayServer(event.target.value)}
            />
          </label>
          <p
            className={
              serverInvalid ? "text-xs text-danger" : "text-xs text-ink-muted"
            }
          >
            {t("assistants.mcp.gatewayHint")}
          </p>
        </div>
      )}
      {perPerson ? (
        <OAuthConsentFields
          org={org}
          url={entry.remote?.url ?? ""}
          draft={consent}
          onChange={setConsent}
        />
      ) : needsSecret ? (
        <SecretField field="token" draft={secret} onChange={setSecret} />
      ) : viaGateway ? null : (
        <p className="text-xs text-ink-muted">
          {t("assistants.mcp.noCredential")}
        </p>
      )}
      <fieldset className="space-y-1">
        <legend className="text-xs text-ink-muted">
          {t("assistants.mcp.availableTo")}
        </legend>
        <label className="flex items-center gap-2">
          <input
            type="radio"
            name="availability"
            checked={availability === "selected_projects"}
            onChange={() => setAvailability("selected_projects")}
          />
          {t("assistants.mcp.selected")}
        </label>
        <label className="flex items-center gap-2">
          <input
            type="radio"
            name="availability"
            checked={availability === "all_projects"}
            onChange={() => setAvailability("all_projects")}
          />
          {t("assistants.mcp.every")}
        </label>
      </fieldset>
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex gap-2">
        <Button
          type="submit"
          tone="accent"
          disabled={
            busy ||
            !name ||
            unreadable ||
            serverInvalid ||
            (needsSecret && !secret.text) ||
            (perPerson && problemOfConsent(consent) !== null)
          }
        >
          {busy
            ? t("assistants.library.installing")
            : t("assistants.library.install")}
        </Button>
        <Button onClick={onDone}>{t("assistants.library.cancel")}</Button>
      </div>
    </form>
  );
}

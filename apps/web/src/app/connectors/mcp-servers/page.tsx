// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { CatalogueGrid } from "@/components/catalogue/catalogue-grid";
import { McpCard } from "@/components/catalogue/mcp-card";
import { McpDetailDrawer } from "@/components/catalogue/mcp-detail-drawer";
import { McpGatewayCard } from "@/components/admin/mcp-gateway";
import { DocsLink } from "@/components/docs-link";
import { useOrgAdmin } from "@/components/egress/network-tabs";
import {
  openOf,
  RequestForm,
  RequestsList,
} from "@/components/catalogue/mcp-requests";
import { allOrgConnectors } from "@/lib/installed-connectors";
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
  Button,
  buttonClasses,
  ReadState,
  ErrorNote,
  Input,
  tabClasses,
} from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import {
  categoriesOf,
  NO_FILTERS,
  type CatalogueFilters,
} from "@/lib/catalogue";
import {
  authBrief,
  featuredOf,
  filterMcpEntries,
  formedUrl,
  hostOf,
  inScope,
  OPERATOR_TOGGLE,
  routesOf,
  settingsBody,
  settingsOf,
  showsFeatured,
  signsInPerPerson,
  whyNot,
} from "@/lib/mcp-catalogue";
import { SERVER_PATTERN } from "@/lib/mcp-gateway";
import { useSession } from "@/lib/session";
import type {
  ConnectorEnablement,
  McpCatalogueEntry,
  McpRequest,
} from "@/lib/types";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { rich } from "@/components/assistants/rich";

const TOGGLES: { key: string; label: MessageKey }[] = [
  { key: "official", label: "assistants.mcp.toggleOfficial" },
  { key: "installable", label: "assistants.mcp.toggleInstallable" },
  { key: OPERATOR_TOGGLE, label: "assistants.mcp.toggleOperator" },
];

type View = "library" | "requests" | "gateway";

/**
 * The library of well-known MCP servers (ADR 0065). An entry is an offer: installing one declares an ordinary
 * MCP connector — the secret by reference, its tools born closed — and only the organisation's administrator can.
 * The page opens on the hosted servers (a local process needs an operator to host it, a checkbox brings them
 * back), a short reviewed row of featured ones, then every card, compact: a click opens the detail drawer.
 * The gateway the organisation's MCP traffic may go through (ADR 0105) is a view of this page, for its
 * administrators: `?view=gateway` opens on it.
 */
export default function McpCataloguePage() {
  const { t } = useMessages();
  const { org } = useSession();
  const catalogue = useQuery({
    queryKey: ["mcp-catalogue", org],
    queryFn: () => api.mcpCatalogue(org),
  });
  const client = useQueryClient();
  const router = useRouter();
  const requests = useQuery({
    queryKey: ["mcp-requests", org],
    queryFn: () => api.mcpRequests(org, "all"),
    retry: false,
  });
  const [filters, setFilters] = useState<CatalogueFilters>(NO_FILTERS);
  const [view, setView] = useState<View>("library");
  const [installing, setInstalling] = useState<McpCatalogueEntry | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [addingCustom, setAddingCustom] = useState(false);
  // A member's request (ADR 0267): the form to ask for a server, one of the library's or not.
  const [requesting, setRequesting] = useState<{
    entry?: McpCatalogueEntry;
  } | null>(null);
  // The request an administrator is answering by installing: it closes once the server is installed.
  const [approving, setApproving] = useState<McpRequest | null>(null);
  const [requestError, setRequestError] = useState<string | null>(null);
  const [enabling, setEnabling] = useState<{
    enablement: ConnectorEnablement;
    projects: string[];
  } | null>(null);
  const entries = catalogue.data?.entries ?? [];
  const asked = requests.data?.items ?? [];
  const waiting = openOf(asked);
  // The API says who may decide; until it answers, whoever can install an entry is the administrator.
  const isAdmin =
    requests.data?.can_decide ?? entries.some((entry) => entry.can.install);
  const requested = new Set(waiting.flatMap((r) => (r.entry_id ? [r.entry_id] : [])));
  const anyInstalled = entries.some((e) => (e.installed_as ?? []).length > 0);
  // The tool count of a card: what the installed connectors report. A person who cannot read them sees no count.
  const connectors = useQuery({
    queryKey: ["org-connectors", org, "all"],
    queryFn: () => allOrgConnectors(org),
    enabled: anyInstalled,
    retry: false,
  });
  const counts = new Map(
    (connectors.data ?? []).map((c) => [c.name, c.operation_count ?? 0]),
  );
  const pool = inScope(entries, filters);
  const shown = filterMcpEntries(entries, filters);
  const featured = showsFeatured(filters) ? featuredOf(entries) : [];
  const featuredIds = new Set(featured.map((e) => e.id));
  const rest = shown.filter((e) => !featuredIds.has(e.id));
  const detail = entries.find((e) => e.id === detailId) ?? null;
  const card = (entry: McpCatalogueEntry) => (
    <Entry
      org={org}
      entry={entry}
      tools={toolsOf(entry, counts)}
      canRequest={!isAdmin && requests.isSuccess}
      requested={requested.has(entry.id)}
      onOpen={() => setDetailId(entry.id)}
      onInstall={() => setInstalling(entry)}
      onRequest={() => setRequesting({ entry })}
    />
  );
  // Approve: the install form opens ready to fill, on the server asked for.
  function approve(request: McpRequest) {
    setRequestError(null);
    // A plugin is installed on its own page, which answers the request (S100-12).
    if (request.plugin) {
      router.push(`/library/plugins/${encodeURIComponent(request.plugin)}`);
      return;
    }
    if (!request.entry_id) {
      setApproving(request);
      setAddingCustom(true);
      return;
    }
    const entry = entries.find((e) => e.id === request.entry_id);
    if (!entry) {
      setRequestError(t("assistants.mcp.request.gone"));
      return;
    }
    setApproving(request);
    setInstalling(entry);
  }
  // The inbox's Approve lands here with the request in the address: read once, answered once what it
  // needs has been read (adjusting state while rendering, not in an effect).
  // From the router, not `window.location`: a click inside the console mounts this page before the
  // address bar changes, and the request was then never read.
  const params = useSearchParams();
  const [arrival, setArrival] = useState(() => params.get("request"));
  if (arrival && isAdmin && requests.data && catalogue.data) {
    setArrival(null);
    const request = waiting.find((r) => r.id === arrival);
    if (request) {
      setView("requests");
      approve(request);
    }
  }
  // `?view=gateway` opens on the gateway, once the session says the person administers the organisation.
  const orgAdmin = useOrgAdmin();
  const [asksGateway, setAsksGateway] = useState(
    () => params.get("view") === "gateway",
  );
  if (asksGateway && orgAdmin && (requests.isSuccess || requests.isError)) {
    setAsksGateway(false);
    setView("gateway");
  }
  const tabs: [View, string][] = [
    ["library", t("assistants.mcp.request.tabLibrary")],
  ];
  if (requests.isSuccess)
    tabs.push([
      "requests",
      t("assistants.mcp.request.tabRequests", { count: waiting.length }),
    ]);
  if (orgAdmin) tabs.push(["gateway", t("admin.gateway.title")]);
  async function closeRequest(connector: string) {
    if (!approving) return;
    await api.approveMcpRequest(org, approving.id, { connector });
    await client.invalidateQueries({ queryKey: ["mcp-requests", org] });
  }
  return (
    <div className="space-y-5">
      <OrgPageHeader
        title={t("assistants.mcp.title")}
        actions={
          // The administrator installs; a member sees the library only (the API decides, ADR 0074).
          isAdmin ? (
            <Button tone="accent" onClick={() => setAddingCustom(true)}>
              {t("assistants.mcp.custom.add")}
            </Button>
          ) : requests.isSuccess ? (
            <Button tone="accent" onClick={() => setRequesting({})}>
              {t("assistants.mcp.request.serverButton")}
            </Button>
          ) : null
        }
      />
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("assistants.mcp.intro")}
        {isAdmin && (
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
      <p>
        <DocsLink slug="build/tools" testId="governed-docs" className="text-sm">
          {t("assistants.mcp.governedDocs")}
        </DocsLink>
      </p>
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
      {tabs.length > 1 && (
        <div
          role="tablist"
          aria-label={t("assistants.mcp.request.tabs")}
          className="flex gap-6 border-b border-line"
        >
          {tabs.map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={view === id}
              className={tabClasses(view === id)}
              onClick={() => setView(id)}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      {requestError && <ErrorNote>{requestError}</ErrorNote>}
      {view === "requests" && requests.isSuccess && (
        <RequestsList
          org={org}
          requests={asked}
          canDecide={isAdmin}
          onApprove={approve}
        />
      )}
      {view === "gateway" && <McpGatewayCard org={org} canEdit={orgAdmin} />}
      {catalogue.data && view !== "gateway" && (view === "library" || !requests.isSuccess) && (
        <>
          <CatalogueFacets
            filters={filters}
            onChange={setFilters}
            categories={categoriesOf(pool)}
            toggles={TOGGLES.map((toggle) => ({
              key: toggle.key,
              label: t(toggle.label),
            }))}
            shown={shown.length}
            total={pool.length}
            noun={t("assistants.mcp.noun")}
          />
          {featured.length > 0 && (
            <section aria-labelledby="featured-title" className="space-y-2">
              <h2
                id="featured-title"
                className="text-sm font-semibold text-ink"
              >
                {t("assistants.mcp.featured")}
              </h2>
              <ul
                className="grid gap-3 md:grid-cols-2 xl:grid-cols-3"
                data-testid="featured-row"
              >
                {featured.map((entry) => (
                  <li key={entry.id} className="flex">
                    {card(entry)}
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section aria-labelledby="all-title" className="space-y-2">
            <h2 id="all-title" className="text-sm font-semibold text-ink">
              {t("assistants.mcp.allServers")}
            </h2>
            <CatalogueGrid
              items={rest}
              keyOf={(entry) => entry.id}
              empty={t("assistants.library.loosen")}
              render={card}
            />
          </section>
        </>
      )}
      {detail && (
        <McpDetailDrawer
          org={org}
          entry={detail}
          onClose={() => setDetailId(null)}
          canRequest={!isAdmin && requests.isSuccess}
          requested={requested.has(detail.id)}
          onRequest={() => {
            setDetailId(null);
            setRequesting({ entry: detail });
          }}
          onInstall={() => {
            setDetailId(null);
            setInstalling(detail);
          }}
          onProjects={(enablement) => {
            setDetailId(null);
            setEnabling({ enablement, projects: detail.can.enable_projects });
          }}
        />
      )}
      {enabling && (
        <EnablementDrawer
          org={org}
          enablement={enabling.enablement}
          projects={enabling.projects}
          onClose={() => setEnabling(null)}
        />
      )}
      {requesting && (
        <InstallDrawer
          title={requesting.entry?.title ?? ""}
          verb={
            requesting.entry
              ? t("assistants.mcp.request.verb")
              : t("assistants.mcp.request.serverButton")
          }
          onClose={() => setRequesting(null)}
        >
          <RequestForm
            org={org}
            entry={requesting.entry}
            onDone={() => setRequesting(null)}
          />
        </InstallDrawer>
      )}
      {addingCustom && (
        <InstallDrawer
          title={t("assistants.mcp.custom.title")}
          verb=""
          onClose={() => {
            setAddingCustom(false);
            setApproving(null);
          }}
        >
          <CustomServerForm
            org={org}
            initialUrl={approving?.url ?? ""}
            onInstalled={approving ? closeRequest : undefined}
            onDone={() => {
              setAddingCustom(false);
              setApproving(null);
            }}
          />
        </InstallDrawer>
      )}
      {installing && (
        <InstallDrawer
          title={installing.title}
          onClose={() => {
            setInstalling(null);
            setApproving(null);
          }}
        >
          <InstallForm
            org={org}
            entry={installing}
            onInstalled={approving ? closeRequest : undefined}
            onDone={() => {
              setInstalling(null);
              setApproving(null);
            }}
          />
        </InstallDrawer>
      )}
    </div>
  );
}

/** The tools of an entry's installed connectors, when every one of them has been discovered; else unknown. */
function toolsOf(
  entry: McpCatalogueEntry,
  counts: Map<string, number>,
): number | null {
  const names = entry.installed_as ?? [];
  if (names.length === 0) return null;
  const known = names.map((name) => counts.get(name) ?? 0);
  return known.every((n) => n > 0) ? known.reduce((a, b) => a + b, 0) : null;
}

/** One card: what it is, what signing in takes, and the one thing to do next. */
function Entry({
  org,
  entry,
  tools,
  canRequest,
  requested,
  onOpen,
  onInstall,
  onRequest,
}: {
  org: string;
  entry: McpCatalogueEntry;
  tools: number | null;
  /** The caller cannot install: they ask an administrator to (ADR 0267). */
  canRequest: boolean;
  /** A request for this server already waits. */
  requested: boolean;
  onOpen: () => void;
  onInstall: () => void;
  onRequest: () => void;
}) {
  const { t } = useMessages();
  const why = whyNot(entry);
  const installed = entry.state === "installed" || entry.state === "update";
  const names = entry.installed_as ?? [];
  const connect =
    installed &&
    signsInPerPerson(entry) &&
    routesOf(entry).includes("direct") &&
    names.length === 1;
  return (
    <McpCard
      id={entry.id}
      title={entry.title}
      description={entry.description}
      logo={<VendorLogo name={entry.title} src={entry.icon_url} />}
      facts={[
        authBrief(entry),
        ...(tools !== null ? [t("assistants.mcp.toolCount", { count: tools })] : []),
        ...(entry.state === "update" ? [t("assistants.mcp.update")] : []),
      ]}
      onOpen={onOpen}
      action={
        connect ? (
          <Link
            href={`/me/connected-accounts/${encodeURIComponent(names[0]!)}/connect?org=${encodeURIComponent(org)}`}
            className={buttonClasses("primary", "sm")}
            data-testid={`connect-${names[0]}`}
          >
            {t("assistants.mcp.connectShort")}
          </Link>
        ) : installed ? (
          <Button size="sm" onClick={onOpen}>
            {t("assistants.library.installed")}
          </Button>
        ) : canRequest ? (
          <Button
            tone="accent"
            size="sm"
            disabled={requested}
            onClick={onRequest}
          >
            {requested
              ? t("assistants.mcp.request.requested")
              : t("assistants.mcp.request.action")}
          </Button>
        ) : (
          <Button
            tone="accent"
            size="sm"
            disabled={!entry.can.install || why !== null}
            title={why ?? undefined}
            onClick={onInstall}
          >
            {t("assistants.library.install")}
          </Button>
        )
      }
    />
  );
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
  onInstalled,
}: {
  org: string;
  entry: McpCatalogueEntry;
  onDone: () => void;
  /** Told the connector's name once it is installed (it closes the member's request, ADR 0267). */
  onInstalled?: (connector: string) => Promise<void>;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const routes = routesOf(entry);
  const [route, setRoute] = useState<"direct" | "gateway">(
    routes.includes("direct") ? "direct" : "gateway",
  );
  const viaGateway = route === "gateway";
  // A server the organisation runs itself: its address is formed from what is typed here (finding #953); through
  // the gateway, the gateway holds it and nothing is asked.
  const asked = viaGateway ? [] : settingsOf(entry);
  const [settings, setSettings] = useState<Record<string, string>>({});
  const settingsReady = asked.length === 0 || settingsBody(entry, settings) !== null;
  const serverUrl = formedUrl(entry, settings);
  // An OAuth server installed directly: each person signs in, the organisation holds no credential (ADR 0261).
  const perPerson =
    signsInPerPerson(entry) &&
    !viaGateway &&
    Boolean(entry.remote ?? entry.remote_template);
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
      const url = serverUrl;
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
            ...(asked.length > 0
              ? { settings: settingsBody(entry, settings) ?? {} }
              : {}),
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
    await onInstalled?.(created).catch(() => undefined);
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
      {serverUrl && !viaGateway && (
        <p className="text-xs text-ink-muted" data-testid="install-server-url">
          {rich(t("assistants.mcp.server"), {
            url: <code>{serverUrl}</code>,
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
              serverInvalid ? "text-xs text-danger-text" : "text-xs text-ink-muted"
            }
          >
            {t("assistants.mcp.gatewayHint")}
          </p>
        </div>
      )}
      {asked.length > 0 && (
        <fieldset className="space-y-2" data-testid="install-settings">
          <legend className="text-xs text-ink-muted">
            {t("assistants.mcp.settings")}
          </legend>
          {asked.map((setting) => (
            <label key={setting.name} className="block space-y-1">
              <span className="text-xs text-ink-muted" data-verbatim>
                {setting.title}
              </span>
              <Input
                className="w-full"
                type={setting.kind === "url" ? "url" : "text"}
                required
                placeholder={
                  setting.kind === "url" ? "https://" : setting.name
                }
                value={settings[setting.name] ?? ""}
                onChange={(event) =>
                  setSettings((current) => ({
                    ...current,
                    [setting.name]: event.target.value,
                  }))
                }
              />
              <span className="block text-xs text-ink-muted">
                {setting.description ? (
                  <span data-verbatim>{setting.description} </span>
                ) : null}
                {setting.kind === "url"
                  ? t("assistants.mcp.settingUrlHint")
                  : t("assistants.mcp.settingStringHint")}
              </span>
            </label>
          ))}
        </fieldset>
      )}
      {perPerson ? (
        <OAuthConsentFields
          org={org}
          url={serverUrl}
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
            !settingsReady ||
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

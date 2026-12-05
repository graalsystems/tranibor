// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { CatalogueGrid } from "@/components/catalogue/catalogue-grid";
import { McpCard } from "@/components/catalogue/mcp-card";
import { McpDetailDrawer } from "@/components/catalogue/mcp-detail-drawer";
import { DocsLink } from "@/components/docs-link";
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
  hostOf,
  inScope,
  OPERATOR_TOGGLE,
  routesOf,
  showsFeatured,
  signsInPerPerson,
  whyNot,
} from "@/lib/mcp-catalogue";
import { SERVER_PATTERN } from "@/lib/mcp-gateway";
import { useSession } from "@/lib/session";
import type { ConnectorEnablement, McpCatalogueEntry } from "@/lib/types";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { rich } from "@/components/assistants/rich";

const TOGGLES: { key: string; label: MessageKey }[] = [
  { key: "official", label: "assistants.mcp.toggleOfficial" },
  { key: "installable", label: "assistants.mcp.toggleInstallable" },
  { key: OPERATOR_TOGGLE, label: "assistants.mcp.toggleOperator" },
];

/**
 * The library of well-known MCP servers (ADR 0065). An entry is an offer: installing one declares an ordinary
 * MCP connector — the secret by reference, its tools born closed — and only the organisation's administrator can.
 * The page opens on the hosted servers (a local process needs an operator to host it, a checkbox brings them
 * back), a short reviewed row of featured ones, then every card, compact: a click opens the detail drawer.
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
  const [detailId, setDetailId] = useState<string | null>(null);
  const [addingCustom, setAddingCustom] = useState(false);
  const [enabling, setEnabling] = useState<{
    enablement: ConnectorEnablement;
    projects: string[];
  } | null>(null);
  const entries = catalogue.data?.entries ?? [];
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
      onOpen={() => setDetailId(entry.id)}
      onInstall={() => setInstalling(entry)}
    />
  );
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
      {catalogue.data && (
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
  onOpen,
  onInstall,
}: {
  org: string;
  entry: McpCatalogueEntry;
  tools: number | null;
  onOpen: () => void;
  onInstall: () => void;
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

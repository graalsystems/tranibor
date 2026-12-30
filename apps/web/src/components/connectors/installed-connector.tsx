// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import {
  ConfigurationNeeded,
  configurationGaps,
  serverIsStarting,
  whatItWaitsFor,
} from "@/components/connectors/configuration-needed";
import { richMessage } from "@/components/admin/rich-message";
import { Confirmation, ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  OperationsPanel,
  operationsSummary,
} from "@/components/connectors/operations-panel";
import { webSearchType } from "@/components/connectors/declare-connector";
import { MemberSecretsAdmin } from "@/components/connectors/member-secrets-admin";
import { ReservedNote } from "@/components/connectors/reservation";
import {
  egressFlag,
  useEgressGuard,
} from "@/components/egress/egress-provider";
import { ConnectorAccess } from "@/components/connectors/connector-access";
import { ConnectorDataClass } from "@/components/connectors/connector-data-class";
import { ConnectorProfiles } from "@/components/connectors/connector-profiles";
import {
  HostsItNoLongerUses,
  useHostsLeftOpen,
} from "@/components/connectors/connector-hosts";
import { OrgPageHeader } from "@/components/org-page-header";
import { OutpostConnectorFields } from "@/components/outposts/connector-fields";
import { RefusalNote } from "@/components/outposts/refusal";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import {
  SchemaForm,
  startingValues,
  missingFields,
  withoutFields,
  type JsonSchema,
} from "@/components/schema-form";
import {
  AddKey,
  SecretField,
  inSlotOrder,
  type SecretDraft,
} from "@/components/secret-field";
import { SourceName } from "@/components/source-name";
import {
  Alert,
  Badge,
  Breadcrumbs,
  Button,
  Card,
  ErrorNote,
  Input,
  Select,
  Textarea,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { kindLabel } from "@/lib/connector-kinds";
import { dataHandlingProblems } from "@/lib/data-handling";
import { discoverySummary } from "@/lib/discovery";
import { shortDate, someOf } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import {
  authModeLabel,
  connectorTitle,
  operationCount,
} from "@/lib/installed-connectors";
import {
  OUTPOST_CONNECTOR_TYPE,
  isOutpostWrite,
  outpostConfigProblems,
  refusalOf,
  routeRefusal,
  type OutpostRefusal,
} from "@/lib/outposts";
import { canAdministerConnectors } from "@/lib/memberships";
import { pluginHref } from "@/lib/plugins";
import { connectorTargets, presetOfMcpUrl } from "@/lib/procedures";
import { useSession } from "@/lib/session";
import type { ConnectorSecretState, OrgConnector } from "@/lib/types";

/** The longest description the API keeps (`OrgConnectorUpdate.description`). */
const DESCRIPTION_MAX = 500;
/** How often the page of a connector whose server is starting reads it again. */
const STARTING_REFRESH_MS = 15_000;
/** The longest name people read of a connector, as the API bounds it (ADR 0292). */
const TITLE_MAX = 80;

/**
 * One installed connector's page (OR-1204-22): what it is for, its version, its address, how the
 * platform signs in to it, which projects reach it, when and by whom it was installed; its settings
 * and secrets; and every one of its tools with their policies. The installed list is a table whose
 * rows open this page.
 */
export function InstalledConnectorView({
  org,
  name,
  discovery,
  openSettings = false,
}: {
  org: string;
  name: string;
  /** What the first discovery found, when the catalogue just installed it. */
  discovery?: string | null;
  /** A link that asks for its settings (a plugin's server to configure). */
  openSettings?: boolean;
}) {
  const { t } = useMessages();
  const { me } = useSession();
  const canAdminister = canAdministerConnectors(me?.memberships ?? [], org);
  // Bumped by the "Configure" button of the panel that says what a server lacks: it opens the settings.
  const [asked, setAsked] = useState(0);
  const connector = useQuery({
    queryKey: ["org-connectors", org, "one", name],
    queryFn: () => api.orgConnector(org, name),
    retry: (count, error) =>
      !(error instanceof ApiError && error.status === 404) && count < 2,
    // The schedule asks a server that is starting again at its next round: the page follows.
    refetchInterval: ({ state }) =>
      state.data && serverIsStarting(state.data) ? STARTING_REFRESH_MS : false,
  });
  const trail = (
    <Breadcrumbs
      steps={[
        { label: t("admin.connectors.title"), href: "/connectors/installed" },
        { label: name },
      ]}
    />
  );
  if (connector.error) {
    const missing =
      connector.error instanceof ApiError && connector.error.status === 404;
    return (
      <div className="space-y-4">
        {trail}
        <ErrorNote>
          {missing
            ? t("admin.connectors.detail.notFound", { name })
            : String(connector.error)}
        </ErrorNote>
      </div>
    );
  }
  if (!connector.data)
    return (
      <div className="space-y-4">
        {trail}
        <p className="text-sm text-ink-muted">{t("admin.common.reading")}</p>
      </div>
    );
  const instance = connector.data;
  return (
    <div className="space-y-5" data-testid={`connector-${instance.name}`}>
      {trail}
      <OrgPageHeader
        title={<span data-verbatim>{connectorTitle(instance)}</span>}
        actions={<Uninstall org={org} instance={instance} />}
      />
      <HostsItNoLongerUses org={org} name={instance.name} />
      {discovery !== undefined && discovery !== null && (
        <p
          className="max-w-3xl text-sm"
          role="status"
          data-testid="installed-from-catalogue"
        >
          {richMessage(t("admin.connectors.installed"), {
            name: <strong data-verbatim>{instance.name}</strong>,
          })}
          {discovery
            ? ` ${t("admin.connectors.tools", { list: discovery })}`
            : ""}{" "}
          {t("admin.connectors.openTools")}
        </p>
      )}
      <About
        org={org}
        instance={instance}
        onConfigure={() => setAsked(asked + 1)}
      />
      <Settings
        org={org}
        instance={instance}
        // A server that waits for its configuration opens on its settings.
        open={
          openSettings ||
          (!!instance.server && instance.status === "unconfigured")
        }
        asked={asked}
      />
      {/* The secrets a plugin's server asks of each member: who has set one, for the administrator (ADR 0278). */}
      {canAdminister &&
        (instance.server?.member_secret_fields?.length ?? 0) > 0 && (
          <MemberSecretsAdmin org={org} name={instance.name} />
        )}
      <Tools org={org} instance={instance} />
    </div>
  );
}

/** What the connector is: its description (an administrator edits it), version, address, sign-in, reach. */
function About({
  org,
  instance,
  onConfigure,
}: {
  org: string;
  instance: OrgConnector;
  onConfigure: () => void;
}) {
  const { t } = useMessages();
  const plugin = instance.server;
  const gaps = configurationGaps(instance);
  const starting = serverIsStarting(instance);
  return (
    <Card title={t("admin.connectors.detail.about")}>
      <div className="space-y-4 text-sm">
        <Description org={org} instance={instance} />
        <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[auto_1fr]">
          <Fact label={t("admin.connectors.detail.name")}>
            <Naming org={org} instance={instance} />
          </Fact>
          <Fact label={t("admin.connectors.detail.kind")}>
            <span className="inline-flex flex-wrap items-center gap-2">
              <Badge tone="neutral">{kindLabel(instance.kind)}</Badge>
              <code className="text-xs">{instance.type}</code>
              <Route instance={instance} />
            </span>
          </Fact>
          <Fact label={t("admin.connectors.table.version")}>
            {instance.version ? (
              <span data-testid="connector-version">{instance.version}</span>
            ) : (
              <span className="text-ink-muted">
                {t("admin.connectors.detail.noVersion")}
              </span>
            )}
          </Fact>
          <Fact label={t("admin.connectors.detail.url")}>
            {instance.url ? (
              <code className="break-all text-xs" data-testid="connector-url">
                {instance.url}
              </code>
            ) : (
              <span className="text-ink-muted">
                {t("admin.connectors.detail.noUrl")}
              </span>
            )}
          </Fact>
          <Fact label={t("admin.connectors.detail.auth")}>
            <span data-testid="connector-auth">
              {authModeLabel(instance, t)}
            </span>
          </Fact>
          <Fact label={t("admin.connectors.availableTo")}>
            {instance.exclusive_project ? (
              <ReservedNote
                project={instance.exclusive_project}
                servesAs={instance.serves_as}
              />
            ) : (
              <Availability org={org} instance={instance} />
            )}
          </Fact>
          <Fact label={t("admin.connectors.access.label")}>
            <ConnectorAccess org={org} instance={instance} />
          </Fact>
          <Fact label={t("partsB.dataClassField.label")}>
            <ConnectorDataClass org={org} instance={instance} />
          </Fact>
          {instance.type === "mcp" && !plugin && (
            <Fact label={t("partsB.connectorProfiles.label")}>
              <ConnectorProfiles org={org} instance={instance} />
            </Fact>
          )}
          <Fact label={t("admin.connectors.detail.installed")}>
            <span data-testid="connector-installed">
              {instance.created_at
                ? instance.created_by
                  ? t("admin.connectors.detail.installedOnBy", {
                      date: shortDate(instance.created_at),
                      who: instance.created_by,
                    })
                  : shortDate(instance.created_at)
                : (instance.created_by ?? "—")}
            </span>
          </Fact>
          {instance.catalogue_entry && !plugin && (
            <Fact label={t("admin.connectors.detail.fromCatalogue")}>
              <code className="text-xs">{instance.catalogue_entry}</code>
            </Fact>
          )}
          <Fact label={t("admin.connectors.detail.state")}>
            <span className="inline-flex flex-wrap items-center gap-2">
              <Badge
                tone={
                  instance.status === "error"
                    ? "danger"
                    : instance.status === "ok" ||
                        (instance.status === "deployed" && !starting)
                      ? "ok"
                      : instance.status === "unconfigured"
                        ? "warn"
                        : "neutral"
                }
              >
                {instance.status === "needs_person"
                  ? t("admin.connectors.detail.status.needsPerson")
                  : instance.status === "via_outpost"
                    ? t("admin.connectors.detail.status.viaOutpost")
                    : starting
                      ? t("admin.connectors.detail.status.starting")
                      : instance.status}
              </Badge>
              {instance.last_check_at && (
                <span className="text-xs text-ink-muted">
                  {t("admin.connectors.detail.lastCheck", {
                    date: shortDate(instance.last_check_at),
                  })}
                </span>
              )}
            </span>
          </Fact>
        </dl>
        {gaps.length > 0 ? (
          <ConfigurationNeeded
            instance={instance}
            gaps={gaps}
            onConfigure={onConfigure}
          />
        ) : starting ? (
          <p role="status" data-testid={`starting-${instance.name}`}>
            {t("admin.connectors.detail.starting")}
          </p>
        ) : (
          instance.last_error && (
            <ErrorNote>
              {plugin && instance.status === "error"
                ? t("admin.connectors.detail.serverFailed", {
                    server: instance.url ?? instance.name,
                    detail: instance.last_error,
                  })
                : instance.last_error}
            </ErrorNote>
          )
        )}
        {plugin && (
          <p
            className="text-sm text-ink-muted"
            data-testid={`plugin-server-${instance.name}`}
          >
            {richMessage(
              t("admin.connectors.pluginServer", { version: plugin.version }),
              { plugin: <strong data-verbatim>{plugin.plugin}</strong> },
            )}{" "}
            <Link href={pluginHref(plugin.plugin)} className="underline">
              {t("admin.connectors.plugins")}
            </Link>
          </p>
        )}
      </div>
    </Card>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-ink-muted">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}

/** The route a connector takes when it is not a direct call: the organisation's gateway, an outpost. */
function Route({ instance }: { instance: OrgConnector }) {
  const { t } = useMessages();
  if (instance.type === "mcp-gateway")
    return (
      <Badge tone="accent" data-testid={`route-${instance.name}`}>
        {typeof instance.config?.server === "string"
          ? t("admin.connectors.viaGatewayServer", {
              server: instance.config.server,
            })
          : t("admin.connectors.viaGateway")}
      </Badge>
    );
  if (instance.type === OUTPOST_CONNECTOR_TYPE)
    return (
      <Badge tone="accent" data-testid={`route-${instance.name}`}>
        {t("admin.connectors.atOutpost", {
          outpost: String(instance.config?.outpost ?? "?"),
          endpoint: String(instance.config?.endpoint ?? "?"),
        })}
      </Badge>
    );
  return null;
}

/**
 * The name people read and the link to the application behind the connector (ADR 0292). The organisation's own
 * wins over what its server announces; the technical name, which tools and addresses use, never changes.
 */
function Naming({ org, instance }: { org: string; instance: OrgConnector }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const ownTitle =
    instance.title_source === "organisation" ? (instance.title ?? "") : "";
  const ownLink =
    instance.website_url_source === "organisation"
      ? (instance.website_url ?? "")
      : "";
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(ownTitle);
  const [link, setLink] = useState(ownLink);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.updateOrgConnector(org, instance.name, {
        title: title.trim(),
        website_url: link.trim(),
      });
      await Promise.all(
        [
          ["org-connectors", org],
          ["ask-connectors", org],
          ["conversation-sources"],
        ].map((queryKey) => client.invalidateQueries({ queryKey })),
      );
      setEditing(false);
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
  if (!editing)
    return (
      <span
        className="inline-flex max-w-full flex-wrap items-center gap-2"
        data-testid="connector-naming"
      >
        <SourceName
          title={connectorTitle(instance)}
          url={instance.website_url}
        />
        {connectorTitle(instance) !== instance.name && (
          <code className="text-xs" data-verbatim>
            {instance.name}
          </code>
        )}
        <Button
          size="sm"
          onClick={() => {
            setTitle(ownTitle);
            setLink(ownLink);
            setEditing(true);
          }}
        >
          {t("admin.connectors.detail.rename")}
        </Button>
      </span>
    );
  return (
    <form
      className="max-w-xl space-y-2"
      data-testid="connector-naming-form"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("admin.connectors.detail.displayName")}
        </span>
        <Input
          className="w-full"
          value={title}
          maxLength={TITLE_MAX}
          placeholder={ownTitle ? instance.name : connectorTitle(instance)}
          onChange={(event) => setTitle(event.target.value)}
        />
      </label>
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("admin.connectors.detail.link")}
        </span>
        <Input
          className="w-full"
          type="url"
          value={link}
          maxLength={500}
          placeholder={(!ownLink && instance.website_url) || "https://"}
          onChange={(event) => setLink(event.target.value)}
        />
      </label>
      <p className="text-xs text-ink-muted">
        {t("admin.connectors.detail.namingHelp", { name: instance.name })}
      </p>
      <span className="flex flex-wrap gap-2">
        <Button size="sm" tone="primary" type="submit" disabled={busy}>
          {t("admin.connectors.detail.saveNaming")}
        </Button>
        <Button size="sm" disabled={busy} onClick={() => setEditing(false)}>
          {t("partsA.common.cancel")}
        </Button>
      </span>
      {error && <ErrorNote>{error}</ErrorNote>}
    </form>
  );
}

/**
 * What the connector is for, in one sentence. The organisation's own wins; without one, its plugin's or
 * what its server said of itself shows, marked as such. Only an administrator changes it: the API says no
 * to anyone else, and the refusal shows here.
 */
function Description({
  org,
  instance,
}: {
  org: string;
  instance: OrgConnector;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [editing, setEditing] = useState(false);
  const own = instance.description_source === "organisation";
  const [draft, setDraft] = useState(own ? (instance.description ?? "") : "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function save(text: string) {
    setBusy(true);
    setError(null);
    try {
      await api.updateOrgConnector(org, instance.name, { description: text });
      await client.invalidateQueries({ queryKey: ["org-connectors", org] });
      setEditing(false);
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
  if (editing)
    return (
      <form
        className="space-y-2"
        onSubmit={(event) => {
          event.preventDefault();
          void save(draft.trim());
        }}
      >
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">
            {t("admin.connectors.detail.description")}
          </span>
          <Textarea
            className="w-full"
            rows={2}
            value={draft}
            maxLength={DESCRIPTION_MAX}
            placeholder={
              instance.description ??
              t("admin.connectors.detail.descriptionPlaceholder")
            }
            onChange={(event) => setDraft(event.target.value)}
          />
        </label>
        <span className="flex flex-wrap gap-2">
          <Button size="sm" tone="primary" type="submit" disabled={busy}>
            {t("admin.connectors.detail.saveDescription")}
          </Button>
          {own && (
            <Button size="sm" disabled={busy} onClick={() => void save("")}>
              {t("admin.connectors.detail.clearDescription")}
            </Button>
          )}
          <Button size="sm" disabled={busy} onClick={() => setEditing(false)}>
            {t("partsA.common.cancel")}
          </Button>
        </span>
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    );
  return (
    <div className="flex items-start gap-3" data-testid="connector-description">
      <div className="min-w-0 flex-1 space-y-1">
        {instance.description ? (
          <p className="max-w-3xl" data-verbatim>
            {instance.description}
          </p>
        ) : (
          <p className="text-ink-muted">
            {t("admin.connectors.detail.noDescription")}
          </p>
        )}
        {instance.description_source === "plugin" && (
          <p className="text-xs text-ink-muted">
            {t("admin.connectors.detail.fromPlugin")}
          </p>
        )}
        {instance.description_source === "server" && (
          <p className="text-xs text-ink-muted">
            {t("admin.connectors.detail.fromServer")}
          </p>
        )}
      </div>
      <Button
        size="sm"
        onClick={() => {
          setDraft(own ? (instance.description ?? "") : "");
          setEditing(true);
        }}
      >
        {t("admin.connectors.detail.editDescription")}
      </Button>
    </div>
  );
}

/** Removes the connector, with its tools and their policies, after a confirmation. */
function Uninstall({ org, instance }: { org: string; instance: OrgConnector }) {
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const hosts = useHostsLeftOpen(org, instance.server ? [] : [instance.name]);
  // A plugin's server goes with its plugin: the API refuses it here (409), so the page says where instead.
  if (instance.server)
    return (
      <Link
        href={pluginHref(instance.server.plugin)}
        className="text-sm underline"
      >
        {t("admin.connectors.detail.uninstallWithPlugin")}
      </Link>
    );
  return (
    <ConfirmedGesture
      tonDuBouton="danger"
      question={
        <>
          {richMessage(t("admin.connectors.table.uninstallOne"), {
            name: <strong data-verbatim>{instance.name}</strong>,
          })}
          {hosts.choice}
        </>
      }
      confirmer={t("admin.connectors.table.uninstall")}
      action={async () => {
        await api.deleteOrgConnector(org, instance.name);
        await hosts.afterwards();
        await client.invalidateQueries({ queryKey: ["org-connectors", org] });
        await client.invalidateQueries({ queryKey: ["mcp-catalogue", org] });
        router.push("/connectors/installed");
      }}
    >
      {t("admin.connectors.table.uninstall")}
    </ConfirmedGesture>
  );
}

/**
 * Ask offers a connector opened to it whatever these policies say (ADR 0282): without this note, "all closed"
 * reads as if nobody could use the tools. Only who may read what Ask is offered sees it.
 */
function OpenToAsk({ org, name }: { org: string; name: string }) {
  const { t } = useMessages();
  const read = useQuery({
    queryKey: ["ask-connectors", org],
    queryFn: () => api.askConnectors(org),
    retry: false,
  });
  if (!read.data?.items.some((c) => c.name === name && c.offered)) return null;
  return (
    <div data-testid={`open-to-ask-${name}`}>
      <Alert tone="accent">
        {t("admin.connectors.openToAsk")}{" "}
        <Link href="/admin/ask" className="underline">
          {t("admin.connectors.openToAskLink")}
        </Link>
      </Alert>
    </div>
  );
}

/** Every tool of the connector with its policy (the panel of #2650), and the discovery that refreshes them. */
function Tools({ org, instance }: { org: string; instance: OrgConnector }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [diff, setDiff] = useState<string | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  // A connector at an outpost: discovery's refusal is the route's (ADR 0149 §7), shown with what it names.
  const [refused, setRefused] = useState<OutpostRefusal | null>(null);
  const atOutpost = instance.type === OUTPOST_CONNECTOR_TYPE;
  const operations = instance.operations ?? [];
  const mcp = instance.kind === "mcp";
  async function discover() {
    setErreur(null);
    setRefused(null);
    setDiff(null);
    try {
      setDiff(
        discoverySummary(
          await api.discoverConnectorOperations(org, instance.name),
        ),
      );
      await client.invalidateQueries({ queryKey: ["org-connectors", org] });
    } catch (cause) {
      const refusal = refusalOf(cause);
      if (atOutpost && routeRefusal(refusal)) {
        setRefused(refusal);
        return;
      }
      // The API recorded why on the connector: a plugin's server that waits for a step says which.
      const waits = instance.server
        ? await client
            .fetchQuery({
              queryKey: ["org-connectors", org, "one", instance.name],
              queryFn: () => api.orgConnector(org, instance.name),
            })
            .then((now) => whatItWaitsFor(now, t))
            .catch(() => null)
        : null;
      setErreur(
        waits ??
          (cause instanceof Error
            ? cause.message
            : t("admin.connectors.discoveryFailed")),
      );
    }
  }
  return (
    <Card
      title={
        mcp
          ? t("admin.connectors.detail.tools", {
              count: operationCount(instance),
            })
          : t("admin.connectors.detail.operations", {
              count: operationCount(instance),
            })
      }
      action={
        <span className="inline-flex flex-wrap items-center justify-end gap-2">
          {operations.length > 0 && (
            <span
              className="text-xs text-ink-muted"
              data-testid={`summary-${instance.name}`}
            >
              {operationsSummary(operations, t, mcp ? "tools" : "operations")}
            </span>
          )}
          {mcp && (
            <Button size="sm" onClick={() => void discover()}>
              {t("admin.connectors.discover")}
            </Button>
          )}
        </span>
      }
    >
      <div className="space-y-3">
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("admin.connectors.operationsIntro")}
        </p>
        {mcp && <OpenToAsk org={org} name={instance.name} />}
        {diff && (
          <p className="text-sm" role="status">
            {diff}
          </p>
        )}
        {erreur && <ErrorNote>{erreur}</ErrorNote>}
        {refused && <RefusalNote refusal={refused} />}
        {operations.length === 0 ? (
          <p className="text-sm text-ink-muted">
            {mcp
              ? t("admin.connectors.noTool")
              : t("admin.connectors.noOperation")}
          </p>
        ) : (
          <OperationsPanel
            org={org}
            connector={instance.name}
            operations={operations}
            atOutpost={(operation) => isOutpostWrite(instance, operation)}
          />
        )}
      </div>
    </Card>
  );
}

/** Its settings and secrets, with the schema of its type (or its plugin's server's own, ADR 0096). */
function Settings({
  org,
  instance,
  open,
  asked,
}: {
  org: string;
  instance: OrgConnector;
  open: boolean;
  asked: number;
}) {
  const types = useQuery({
    queryKey: ["connector-types"],
    queryFn: () => api.connectorTypes(),
  });
  const type = (types.data ?? []).find(
    (ct) => ct.kind === instance.kind && ct.type === instance.type,
  );
  const anchor = `connector-settings-${instance.name}`;
  // The settings a link asks for are brought into view (a plugin's server to configure).
  useEffect(() => {
    if (open || asked > 0)
      document.getElementById(anchor)?.scrollIntoView?.({ block: "start" });
  }, [open, asked, anchor]);
  return (
    <div id={anchor}>
      {/* A plugin's server is configured by its own schema and secret fields, not the `mcp` type's (ADR 0096). */}
      <Secrets
        org={org}
        instance={instance}
        fields={instance.server?.secret_fields ?? type?.secret_fields ?? []}
        pooled={type?.pooled_fields ?? []}
        schema={instance.server?.config_schema ?? type?.config_schema}
        open={open}
        asked={asked}
      />
    </div>
  );
}

/**
 * The secrets of a declared connector, and its settings (ADR 0058). A secret is typed once: the
 * console only knows that it is set, when and by whom, and offers to replace or clear it. The
 * settings (its configuration) are edited in place.
 */
function Secrets({
  org,
  instance,
  fields,
  pooled = [],
  schema,
  open = false,
  asked = 0,
}: {
  org: string;
  instance: OrgConnector;
  fields: string[];
  pooled?: string[];
  schema?: unknown;
  open?: boolean;
  /** Bumped when the "Configure" button asks for the settings, which a manual close had hidden. */
  asked?: number;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const guard = useEgressGuard();
  // `null` follows `open` (the link's `?connector=`, which can arrive after the first render of a client
  // navigation); a click takes over.
  const [toggled, setEditing] = useState<boolean | null>(null);
  const editing = toggled ?? open;
  // A new ask takes over from a manual toggle (adjusted while rendering, not in an effect).
  const [seen, setSeen] = useState(asked);
  if (seen !== asked) {
    setSeen(asked);
    setEditing(true);
  }
  // A plugin's server says itself what it needs: an object with named fields (`user_consent`) is drawn as its
  // fields, and what its schema fixes or proposes is already filled in (S100-18).
  const ofPlugin = instance.server != null;
  const [config, setConfig] = useState<Record<string, unknown>>(() =>
    ofPlugin
      ? startingValues(
          withoutFields((schema ?? {}) as JsonSchema, fields),
          instance.config ?? {},
          (schema ?? {}) as JsonSchema,
        )
      : (instance.config ?? {}),
  );
  const [erreur, setErreur] = useState<string | null>(null);
  // An edit is judged as a declaration (ADR 0149 §1): its refusals are shown as the API gives them.
  const atOutpost = instance.type === OUTPOST_CONNECTOR_TYPE;
  const [refused, setRefused] = useState<OutpostRefusal | null>(null);
  // Slots being added (`api_key.2`, ADR 0089): shown as "not set" until their first value is typed.
  const [adding, setAdding] = useState<string[]>([]);
  // A field starting with `_` is the platform's (a plugin server's `_server_token`): no route sets it.
  const names = inSlotOrder([
    ...fields,
    ...(instance.secrets ?? []).map((s) => s.field),
    ...adding,
  ]).filter((f) => !f.startsWith("_"));
  const refresh = () => {
    // Its hosts too: moved, it leaves the former one open, and the page says so.
    void client.invalidateQueries({ queryKey: ["egress", org] });
    return client.invalidateQueries({ queryKey: ["org-connectors", org] });
  };
  // A secret is never a setting: the descriptor lists its secret fields among the properties (for their
  // `x-env` and `x-help`), but they are sealed below, so the form and its "save" rule leave them out.
  const wholeSchema = (schema ?? {
    type: "object",
    properties: {},
  }) as JsonSchema;
  const jsonSchema = withoutFields(wholeSchema, fields);
  if (
    names.length === 0 &&
    Object.keys(jsonSchema.properties ?? {}).length === 0
  )
    return null;
  async function saveConfig() {
    setErreur(null);
    setRefused(null);
    try {
      await guard(
        (allow) =>
          api.updateOrgConnector(org, instance.name, {
            config,
            ...egressFlag(allow),
          }),
        {
          gesture: t("admin.connectors.changeSettingsGesture", {
            name: instance.name,
          }),
          origin: `org-connector:${instance.name}`,
          reason: `the ${instance.type} connector ${instance.name}`,
        },
      );
      setEditing(false);
      await refresh();
    } catch (cause) {
      if (atOutpost) setRefused(refusalOf(cause));
      else
        setErreur(
          cause instanceof Error
            ? cause.message
            : t("admin.policyCeiling.refused"),
        );
    }
  }
  return (
    <div
      className="mb-3 space-y-2 border-b border-line pb-3"
      data-testid={`secrets-${instance.name}`}
    >
      <div className="flex items-center gap-2">
        <h3 className="text-sm font-medium">
          {t("admin.connectors.secretsTitle")}
        </h3>
        <Button size="sm" onClick={() => setEditing(!editing)}>
          {editing
            ? t("admin.connectors.closeSettings")
            : t("admin.connectors.editSettings")}
        </Button>
        {/* A plugin's server shows its plugin's procedure, the generic MCP one when it ships none (ADR 0215). */}
        <ProcedurePanel
          target={connectorTargets(instance)}
          preset={
            instance.kind === "mcp" ? presetOfMcpUrl(config.url) : undefined
          }
          autoOpen={false}
        />
      </div>
      {editing && (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            void saveConfig();
          }}
        >
          {atOutpost ? (
            <OutpostConnectorFields
              org={org}
              schema={jsonSchema}
              value={config}
              onChange={(next) => {
                setRefused(null);
                setConfig(next);
              }}
              errors={refused?.fields}
            />
          ) : (
            <SchemaForm
              schema={jsonSchema}
              value={config}
              onChange={setConfig}
              nestedObjects={ofPlugin}
              connectorType={webSearchType(instance.kind, instance.type)}
            />
          )}
          <Button
            size="sm"
            tone="primary"
            type="submit"
            disabled={
              missingFields(jsonSchema, config, ofPlugin).length > 0 ||
              dataHandlingProblems(instance.type, config.data_handling).length >
                0 ||
              (atOutpost &&
                Object.keys(outpostConfigProblems(config, jsonSchema)).length >
                  0)
            }
          >
            {t("admin.connectors.saveSettings")}
          </Button>
          {erreur && <ErrorNote>{erreur}</ErrorNote>}
          {refused && !refused.fields && <RefusalNote refusal={refused} />}
        </form>
      )}
      {names.map((field) => {
        const state = (instance.secrets ?? []).find((s) => s.field === field);
        return (
          <ExistingOrNew
            key={field}
            org={org}
            instance={instance}
            field={field}
            state={state}
            hint={wholeSchema.properties?.[field]}
            onDone={refresh}
          />
        );
      })}
      {pooled.map((field) => (
        <AddKey
          key={`add-${field}`}
          field={field}
          taken={names}
          onAdd={(slot) => setAdding([...adding, slot])}
        />
      ))}
    </div>
  );
}

/** A configured field: replace or clear. A field never set: a first value, typed once. */
function ExistingOrNew({
  org,
  instance,
  field,
  state,
  hint,
  onDone,
}: {
  org: string;
  instance: OrgConnector;
  field: string;
  hint?: JsonSchema | undefined;
  state: ConnectorSecretState | undefined;
  onDone: () => Promise<unknown>;
}) {
  const save = async (draft: SecretDraft) => {
    if (draft.mode === "value")
      await api.setOrgConnectorSecret(org, instance.name, field, draft.text);
    else
      await api.updateOrgConnector(org, instance.name, {
        secret_refs: { [field]: draft.text },
      });
    await onDone();
  };
  const clear = async () => {
    await api.clearOrgConnectorSecret(org, instance.name, field);
    await onDone();
  };
  return (
    <SecretField
      field={field}
      state={state}
      hint={hint}
      onSave={save}
      onClear={clear}
    />
  );
}
/**
 * Which projects reach the connector (ADR 0074). Restricting it turns it off for every project until
 * each is enabled, so the switch asks first; going back to every project deletes nothing.
 */
function Availability({
  org,
  instance,
}: {
  org: string;
  instance: OrgConnector;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const current = instance.availability ?? "all_projects";
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function set(next: "all_projects" | "selected_projects") {
    await api.updateOrgConnector(org, instance.name, { availability: next });
    await client.invalidateQueries({ queryKey: ["org-connectors", org] });
    await client.invalidateQueries({ queryKey: ["mcp-catalogue", org] });
  }
  return (
    <div className="mb-3 space-y-2 text-sm">
      <label className="flex items-center gap-2">
        <span className="text-xs text-ink-muted">
          {t("admin.connectors.availableTo")}
        </span>
        <Select
          value={current}
          onChange={(event) => {
            setError(null);
            if (event.target.value === "selected_projects") setAsking(true);
            else
              void set("all_projects").catch((cause) =>
                setError(
                  cause instanceof Error
                    ? cause.message
                    : t("admin.policyCeiling.refused"),
                ),
              );
          }}
        >
          <option value="all_projects">
            {t("admin.connectors.everyProject")}
          </option>
          <option value="selected_projects">
            {t("admin.connectors.selectedProjects")}
          </option>
        </Select>
        {current === "selected_projects" && (
          <span
            className="text-xs text-ink-muted"
            data-testid={`on-in-${instance.name}`}
            title={(instance.enabled_projects ?? []).join(", ") || undefined}
          >
            {(instance.enabled_projects ?? []).length === 0
              ? t("admin.connectors.onInNone")
              : t("admin.connectors.onIn", {
                  list: someOf(instance.enabled_projects ?? []),
                })}
          </span>
        )}
      </label>
      {error && <ErrorNote>{error}</ErrorNote>}
      {asking && (
        <Confirmation
          question={
            <>
              {richMessage(t("admin.connectors.restrictQuestion"), {
                name: <strong data-verbatim>{instance.name}</strong>,
              })}
            </>
          }
          confirmer={t("admin.connectors.restrictConfirm")}
          action={() => set("selected_projects")}
          onDone={() => setAsking(false)}
          onAnnuler={() => setAsking(false)}
        />
      )}
    </div>
  );
}

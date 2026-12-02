// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, useSyncExternalStore } from "react";
import { DeliveryTools, groupConnectors } from "@/components/org-connectors";
import { discoverySummary } from "@/lib/discovery";
import {
  egressFlag,
  useEgressGuard,
} from "@/components/egress/egress-provider";
import { Glossary } from "@/components/glossary";
import { OrgPageHeader } from "@/components/org-page-header";
import { OutpostConnectorFields } from "@/components/outposts/connector-fields";
import {
  OperationStatements,
  type StatementRefusal,
} from "@/components/outposts/operation-statements";
import { RefusalNote } from "@/components/outposts/refusal";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import { dataHandlingProblems } from "@/lib/data-handling";
import {
  SchemaForm,
  missingFields,
  type JsonSchema,
} from "@/components/schema-form";
import {
  AddKey,
  EMPTY_DRAFT,
  SecretField,
  bodyOfDrafts,
  inSlotOrder,
  problemOfDraft,
  type SecretDraft,
} from "@/components/secret-field";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  Input,
  Select,
} from "@/components/ui";
import { api } from "@/lib/api";
import {
  OUTPOST_CONNECTOR_TYPE,
  deliveryOf,
  deliveryPatch,
  isOutpostWrite,
  outpostConfigProblems,
  refusalOf,
  routeRefusal,
  statementRefusals,
  type DeliveryDraft,
  type OutpostRefusal,
} from "@/lib/outposts";
import {
  connectorTarget,
  connectorTargets,
  presetOfMcpUrl,
} from "@/lib/procedures";
import { someOf } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { richMessage } from "@/components/admin/rich-message";
import { useSession } from "@/lib/session";
import { kindLabel, isOrgDeclarable } from "@/lib/connector-kinds";
import type {
  ConnectorOperation,
  ConnectorSecretState,
  OperationPatch,
  OrgConnector,
} from "@/lib/types";
import { Confirmation } from "@/components/confirmed-gesture";

const POLITIQUES = ["allowed", "approval", "forbidden"] as const;
const TON = { allowed: "ok", approval: "warn", forbidden: "danger" } as const;
/** From the loosest to the strictest: moving to a lower rank loosens, and is confirmed (S23-07). */
const RIGUEUR = { allowed: 0, approval: 1, forbidden: 2 } as const;
const WHAT_IT_ALLOWS: Record<(typeof POLITIQUES)[number], MessageKey> = {
  allowed: "admin.connectors.allows.allowed",
  approval: "admin.connectors.allows.approval",
  forbidden: "admin.connectors.allows.forbidden",
};

/**
 * The connectors (ADR 0034), sorted by what they ARE (review of 7 Oct: "it mixes agents,
 * MCPs and API connectors, it is blurry"): the organisation's business systems, which declare
 * their operations; its MCP servers, whose tools are discovered; and, read-only, each project's
 * delivery tools, which are set in the project. Only the organisation's administrator
 * decides the first two; a project can only tighten.
 */
export default function OrgConnectorsPage() {
  const { org } = useSession();
  const { t } = useMessages();
  // The server pages and filters (ADR 0206): the search goes to the query, "More" asks for the next page.
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const instances = useInfiniteQuery({
    queryKey: ["org-connectors", org, "table", search],
    queryFn: ({ pageParam }) =>
      api.orgConnectors(org, {
        q: search || undefined,
        cursor: pageParam,
        limit: 50,
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const loaded = instances.data?.pages.flatMap((page) => page.items);
  // Landing from the catalogue (ADR 0065): the connector just installed is marked, with what its
  // first discovery found.
  const arrival = useArrival();
  // Arriving from Library → Plugins (S43-08): the server's connector is marked and its settings open.
  const focus = useFocus();
  const { metier, mcp } = groupConnectors(loaded ?? []);
  const more = instances.hasNextPage ? "+" : "";
  // A link that names a connector (`?connector=`) must find it: read on until it shows.
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = instances;
  useEffect(() => {
    if (
      focus &&
      loaded &&
      !loaded.some((c) => c.name === focus) &&
      hasNextPage &&
      !isFetchingNextPage
    ) {
      void fetchNextPage();
    }
  }, [focus, loaded, hasNextPage, isFetchingNextPage, fetchNextPage]);
  const lecture = instances.error ? (
    <ErrorNote>{String(instances.error)}</ErrorNote>
  ) : !loaded ? (
    <p className="text-sm text-ink-muted">{t("admin.common.reading")}</p>
  ) : null;
  return (
    <div className="space-y-6">
      <OrgPageHeader title={t("admin.connectors.title")} />
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("admin.connectors.intro")}
      </p>
      <aside
        className="max-w-3xl rounded border border-line bg-surface px-3 py-2 text-sm"
        aria-label={t("admin.connectors.addFromLibrary")}
        data-testid="add-from-catalogues"
      >
        <strong>{t("admin.connectors.addFromLibrary")}</strong>
        <span className="text-ink-muted"> — </span>
        <Link href="/connectors/mcp-servers" className="underline">
          {t("admin.connectors.browseMcp")}
        </Link>
        <span className="text-ink-muted"> · </span>
        <Link href="/connectors/types" className="underline">
          {t("admin.connectors.browseTypes")}
        </Link>
      </aside>
      {arrival && (
        <p
          className="max-w-3xl text-sm"
          role="status"
          data-testid="installed-from-catalogue"
        >
          {richMessage(t("admin.connectors.installed"), {
            name: <strong data-verbatim>{arrival.name}</strong>,
          })}
          {arrival.discovery
            ? ` ${t("admin.connectors.tools", { list: arrival.discovery })}`
            : ""}{" "}
          {t("admin.connectors.openTools")}
        </p>
      )}
      <div className="space-y-3">
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("admin.connectors.operationsIntro")}
        </p>
        <Glossary ici="connectors" ouvert />
      </div>
      <form
        className="flex max-w-3xl items-center gap-2"
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          setSearch(typed.trim());
        }}
      >
        <Input
          aria-label={t("admin.connectors.searchLabel")}
          placeholder={t("admin.connectors.searchPlaceholder")}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
        />
        <Button type="submit" size="sm">
          {t("admin.connectors.search")}
        </Button>
      </form>
      <section
        className="space-y-3"
        aria-labelledby="business"
        data-testid="business-section"
      >
        <h2 id="business" className="text-lg font-semibold">
          {t("admin.connectors.businessCount", {
            count: `${metier.length}${more}`,
          })}
        </h2>
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("admin.connectors.businessIntro")}
        </p>
        {lecture ??
          (metier.length === 0 ? (
            <Empty title={t("admin.connectors.noBusinessTitle")}>
              {t("admin.connectors.noBusiness")}
            </Empty>
          ) : (
            metier.map((instance) => (
              // A source's link (`?connector=`) marks a business system too, without opening its settings.
              <Instance
                key={instance.name}
                org={org}
                instance={instance}
                highlighted={instance.name === focus}
              />
            ))
          ))}
      </section>
      <section
        className="space-y-3"
        aria-labelledby="mcp"
        data-testid="section-mcp"
      >
        <h2 id="mcp" className="text-lg font-semibold">
          {t("admin.connectors.mcpCount", { count: `${mcp.length}${more}` })}
        </h2>
        <p className="max-w-3xl text-sm text-ink-muted">
          {richMessage(t("admin.connectors.mcpIntro"), {
            your: <em>{t("admin.connectors.your")}</em>,
            link: (
              <Link href="/integrations" className="underline">
                {t("admin.connectors.integrations")}
              </Link>
            ),
          })}
        </p>
        {lecture ??
          (mcp.length === 0 ? (
            <Empty
              title={t("admin.connectors.noMcpTitle")}
              action={
                <Link href="/connectors/mcp-servers" className="text-sm underline">
                  {t("admin.connectors.browseMcpLibrary")}
                </Link>
              }
            >
              {t("admin.connectors.noMcp")}
            </Empty>
          ) : (
            mcp.map((instance) => (
              <Instance
                key={instance.name}
                org={org}
                instance={instance}
                highlighted={
                  instance.name === arrival?.name || instance.name === focus
                }
                open={instance.name === focus}
              />
            ))
          ))}
      </section>
      {instances.hasNextPage && (
        <div className="flex justify-center">
          <Button
            size="sm"
            onClick={() => void instances.fetchNextPage()}
            disabled={instances.isFetchingNextPage}
          >
            {t("admin.accounts.more")}
          </Button>
        </div>
      )}
      <DeliveryTools org={org} />
      <Suspense>
        <DeclareInstance org={org} />
      </Suspense>
    </div>
  );
}

/** The backend type of a `web_search` connector, which gives its `data_handling` a structured editor (S40-01j). */
const webSearchType = (kind: string, type: string) =>
  kind === "web_search" ? type : undefined;

const NO_SEARCH = () => "";
const subscribeToLocation = (notify: () => void) => {
  window.addEventListener("popstate", notify);
  return () => window.removeEventListener("popstate", notify);
};

/** The connector a link asks to show (`?connector=`), its settings open: a plugin's server to configure. */
function useFocus(): string | null {
  const search = useSyncExternalStore(
    subscribeToLocation,
    () => window.location.search,
    NO_SEARCH,
  );
  return new URLSearchParams(search).get("connector");
}

/** The connector the catalogue just installed, and what its first discovery found (empty on the server). */
function useArrival(): { name: string; discovery: string } | null {
  const search = useSyncExternalStore(
    subscribeToLocation,
    () => window.location.search,
    NO_SEARCH,
  );
  const params = new URLSearchParams(search);
  const name = params.get("name");
  return name ? { name, discovery: params.get("discovery") ?? "" } : null;
}

function Instance({
  org,
  instance,
  highlighted,
  open,
}: {
  org: string;
  instance: OrgConnector;
  highlighted?: boolean;
  open?: boolean;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const types = useQuery({
    queryKey: ["connector-types"],
    queryFn: () => api.connectorTypes(),
  });
  const type = (types.data ?? []).find(
    (ct) => ct.kind === instance.kind && ct.type === instance.type,
  );
  const anchor = `connector-card-${instance.name}`;
  // The card a link points to is brought into view: the page lists every connector of the organisation.
  useEffect(() => {
    if (highlighted)
      document.getElementById(anchor)?.scrollIntoView?.({ block: "start" });
  }, [highlighted, anchor]);
  const [diff, setDiff] = useState<string | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  // A connector at an outpost: discovery's refusal is the route's (ADR 0149 §7), shown with what it names.
  const [refused, setRefused] = useState<OutpostRefusal | null>(null);
  const atOutpost = instance.type === OUTPOST_CONNECTOR_TYPE;
  async function decouvrir() {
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
      if (atOutpost && routeRefusal(refusal)) setRefused(refusal);
      else
        setErreur(
          cause instanceof Error
            ? cause.message
            : t("admin.connectors.discoveryFailed"),
        );
    }
  }
  const action = (
    // Wraps on a narrow screen: a route's badge (the gateway's, an outpost's) is as long as its names.
    <span className="inline-flex flex-wrap items-center justify-end gap-2">
      <Badge tone="neutral">{kindLabel(instance.kind)}</Badge>
      {instance.type === "mcp-gateway" && (
        <Badge tone="accent" data-testid={`route-${instance.name}`}>
          {typeof instance.config?.server === "string"
            ? t("admin.connectors.viaGatewayServer", {
                server: instance.config.server,
              })
            : t("admin.connectors.viaGateway")}
        </Badge>
      )}
      {atOutpost && (
        <Badge tone="accent" data-testid={`route-${instance.name}`}>
          {t("admin.connectors.atOutpost", {
            outpost: String(instance.config?.outpost ?? "?"),
            endpoint: String(instance.config?.endpoint ?? "?"),
          })}
        </Badge>
      )}
      {instance.kind === "mcp" && (
        <Button size="sm" onClick={() => void decouvrir()}>
          {t("admin.connectors.discover")}
        </Button>
      )}
    </span>
  );
  return (
    <Card
      title={`${instance.name} — ${instance.type}`}
      verbatimTitle
      action={action}
      className={highlighted ? "border-accent" : undefined}
      aria-current={highlighted ? "true" : undefined}
      id={anchor}
      data-testid={`connector-${instance.name}`}
    >
      <Availability org={org} instance={instance} />
      {diff && (
        <p className="mb-2 text-sm" role="status">
          {diff}
        </p>
      )}
      {erreur && <ErrorNote>{erreur}</ErrorNote>}
      {refused && <RefusalNote refusal={refused} />}
      {instance.server && (
        <p
          className="mb-2 text-sm text-ink-muted"
          data-testid={`plugin-server-${instance.name}`}
        >
          {richMessage(
            t("admin.connectors.pluginServer", {
              version: instance.server.version,
            }),
            {
              plugin: <strong data-verbatim>{instance.server.plugin}</strong>,
            },
          )}{" "}
          <Link href="/library/plugins" className="underline">
            {t("admin.connectors.plugins")}
          </Link>
        </p>
      )}
      {/* A plugin's server is configured by its own schema and secret fields, not the `mcp` type's (ADR 0096). */}
      <Secrets
        org={org}
        instance={instance}
        fields={instance.server?.secret_fields ?? type?.secret_fields ?? []}
        pooled={type?.pooled_fields ?? []}
        schema={instance.server?.config_schema ?? type?.config_schema}
        open={open}
      />
      {(instance.operations ?? []).length === 0 ? (
        <p className="text-sm text-ink-muted">
          {instance.kind === "mcp"
            ? t("admin.connectors.noTool")
            : t("admin.connectors.noOperation")}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table
            className="w-full text-sm"
            data-testid={`operations-${instance.name}`}
          >
            <thead className="text-left text-xs text-ink-muted">
              <tr>
                <th className="py-1 font-normal">
                  {t("admin.connectors.col.operation")}
                </th>
                <th className="py-1 font-normal">
                  {t("admin.connectors.col.access")}
                </th>
                <th className="py-1 font-normal">
                  {t("admin.connectors.col.policy")}
                </th>
                <th className="py-1 font-normal">
                  {t("admin.connectors.col.projectGroups")}
                </th>
                <th className="py-1 font-normal">
                  {t("admin.connectors.col.approverGroup")}
                </th>
                <th className="py-1 font-normal">
                  {t("admin.connectors.col.resultCap")}
                </th>
              </tr>
            </thead>
            <tbody>
              {(instance.operations ?? []).map((operation) => (
                <Operation
                  key={operation.name}
                  org={org}
                  connecteur={instance.name}
                  operation={operation}
                  atOutpost={isOutpostWrite(instance, operation)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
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
}: {
  org: string;
  instance: OrgConnector;
  fields: string[];
  pooled?: string[];
  schema?: unknown;
  open?: boolean;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const guard = useEgressGuard();
  // `null` follows `open` (the link's `?connector=`, which can arrive after the first render of a client
  // navigation); a click takes over.
  const [toggled, setEditing] = useState<boolean | null>(null);
  const editing = toggled ?? open;
  const [config, setConfig] = useState<Record<string, unknown>>(
    instance.config ?? {},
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
  const refresh = () =>
    client.invalidateQueries({ queryKey: ["org-connectors", org] });
  const jsonSchema = (schema ?? {
    type: "object",
    properties: {},
  }) as JsonSchema;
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
              connectorType={webSearchType(instance.kind, instance.type)}
            />
          )}
          <Button
            size="sm"
            tone="primary"
            type="submit"
            disabled={
              missingFields(jsonSchema, config).length > 0 ||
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
  onDone,
}: {
  org: string;
  instance: OrgConnector;
  field: string;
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
    <SecretField field={field} state={state} onSave={save} onClear={clear} />
  );
}

/**
 * One operation's rule: its policy, project groups, approver group and result cap. A write of a connector
 * at an outpost (`atOutpost`) also says how it is delivered (ADR 0149 §6): the two statements are drafted
 * on a row of their own, leave with the policy that opens the write or alone, and the API's refusal of a
 * rule that says neither is shown there, on the statements it names.
 */
function Operation({
  org,
  connecteur,
  operation,
  atOutpost = false,
}: {
  org: string;
  connecteur: string;
  operation: ConnectorOperation;
  atOutpost?: boolean;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [groupes, setGroupes] = useState((operation.groups ?? []).join(", "));
  const [approbateurs, setApprobateurs] = useState(
    operation.approver_group ?? "",
  );
  const [erreur, setErreur] = useState<string | null>(null);
  const [assouplir, setAssouplir] = useState<OperationPatch["policy"] | null>(
    null,
  );
  const [cap, setCap] = useState(operation.result_max_bytes?.toString() ?? "");
  const stored = deliveryOf(operation);
  const [draft, setDraft] = useState<DeliveryDraft>(stored);
  const [refused, setRefused] = useState<StatementRefusal | null>(null);
  /** What a change of the rule says of the delivery: the statements drafted (none but at an outpost, where they are shown). */
  const statements = deliveryPatch(operation, draft);
  /** A refusal that names a statement is shown on the statements; `withDetail` false when another place shows the sentence. */
  function heard(cause: unknown, withDetail: boolean): boolean {
    const fields = atOutpost ? statementRefusals(cause) : {};
    if (Object.keys(fields).length === 0) return false;
    setRefused({
      detail: withDetail && cause instanceof Error ? cause.message : null,
      fields,
    });
    return true;
  }
  async function changer(body: OperationPatch) {
    setErreur(null);
    setRefused(null);
    try {
      await api.updateConnectorOperation(org, connecteur, operation.name, body);
      await client.invalidateQueries({ queryKey: ["org-connectors", org] });
    } catch (cause) {
      if (!heard(cause, true))
        setErreur(
          cause instanceof Error
            ? cause.message
            : t("admin.policyCeiling.refused"),
        );
    }
  }
  const lus = groupes
    .split(",")
    .map((g) => g.trim())
    .filter(Boolean);
  return (
    <>
      <tr className="border-t border-line">
        <td className="py-2">
          <code>{operation.name}</code>
          {operation.description && (
            <p className="text-xs text-ink-muted" data-verbatim>
              {operation.description}
            </p>
          )}
          {erreur && <ErrorNote>{erreur}</ErrorNote>}
        </td>
        <td>
          <Badge tone={operation.access === "write" ? "warn" : "neutral"}>
            {operation.access}
          </Badge>
        </td>
        <td>
          <label
            className="sr-only"
            htmlFor={`politique-${connecteur}-${operation.name}`}
          >
            {t("admin.connectors.policyOf", { name: operation.name })}
          </label>
          <Select
            id={`politique-${connecteur}-${operation.name}`}
            className="w-auto"
            value={assouplir ?? operation.policy}
            onChange={(event) => {
              const choisie = event.target.value as keyof typeof RIGUEUR;
              const actuelle = operation.policy as keyof typeof RIGUEUR;
              // Tightening applies at once; loosening opens a write to agents: say so first.
              if (RIGUEUR[choisie] < (RIGUEUR[actuelle] ?? 2))
                setAssouplir(choisie);
              else {
                setAssouplir(null);
                void changer({ policy: choisie });
              }
            }}
          >
            {POLITIQUES.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </Select>
          <span className="ml-2">
            <Badge
              tone={TON[operation.policy as keyof typeof TON] ?? "neutral"}
            >
              {operation.policy}
            </Badge>
          </span>
          {assouplir && (
            <div className="mt-2 max-w-sm">
              <Confirmation
                ton="primary"
                question={t("admin.connectors.loosen", {
                  name: operation.name,
                  policy: assouplir,
                  allows: WHAT_IT_ALLOWS[
                    assouplir as keyof typeof WHAT_IT_ALLOWS
                  ]
                    ? t(
                        WHAT_IT_ALLOWS[
                          assouplir as keyof typeof WHAT_IT_ALLOWS
                        ],
                      )
                    : "",
                })}
                confirmer={t("admin.connectors.setPolicy", {
                  policy: assouplir,
                })}
                action={async () => {
                  setRefused(null);
                  try {
                    // A write at an outpost opens with the statements drafted for it, in the same request.
                    await api.updateConnectorOperation(
                      org,
                      connecteur,
                      operation.name,
                      { policy: assouplir, ...statements },
                    );
                  } catch (cause) {
                    // The sentence stays in the confirmation; the statements it names say so where they are.
                    heard(cause, false);
                    throw cause;
                  }
                  await client.invalidateQueries({
                    queryKey: ["org-connectors", org],
                  });
                }}
                onDone={() => setAssouplir(null)}
                onAnnuler={() => setAssouplir(null)}
              />
            </div>
          )}
        </td>
        <td>
          <form
            className="flex items-center gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              void changer({ groups: lus });
            }}
          >
            <label
              className="sr-only"
              htmlFor={`groupes-${connecteur}-${operation.name}`}
            >
              {t("admin.connectors.groupsOf", { name: operation.name })}
            </label>
            <Input
              id={`groupes-${connecteur}-${operation.name}`}
              className="w-40"
              placeholder={t("admin.connectors.everyProject")}
              value={groupes}
              onChange={(event) => setGroupes(event.target.value)}
            />
            <Button
              size="sm"
              type="submit"
              disabled={lus.join(",") === (operation.groups ?? []).join(",")}
            >
              {t("admin.statements.set")}
            </Button>
          </form>
        </td>
        <td>
          {operation.access === "write" ? (
            <form
              className="flex items-center gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                // Empty clears it: the project's owners decide again.
                void changer({ approver_group: approbateurs.trim() || null });
              }}
            >
              <label
                className="sr-only"
                htmlFor={`approbateurs-${connecteur}-${operation.name}`}
              >
                {t("admin.connectors.approverOf", { name: operation.name })}
              </label>
              <Input
                id={`approbateurs-${connecteur}-${operation.name}`}
                className="w-40"
                placeholder={t("admin.connectors.projectOwners")}
                value={approbateurs}
                onChange={(event) => setApprobateurs(event.target.value)}
              />
              <Button
                size="sm"
                type="submit"
                disabled={
                  approbateurs.trim() === (operation.approver_group ?? "")
                }
              >
                {t("admin.statements.set")}
              </Button>
            </form>
          ) : (
            <span className="text-xs text-ink-muted">
              {t("admin.connectors.readNoApproval")}
            </span>
          )}
        </td>
        <td>
          <ResultCap
            id={`cap-${connecteur}-${operation.name}`}
            operation={operation.name}
            value={cap}
            stored={operation.result_max_bytes ?? null}
            onChange={setCap}
            onSubmit={(bytes) => void changer({ result_max_bytes: bytes })}
          />
        </td>
      </tr>
      {atOutpost && (
        <tr>
          <td colSpan={6} className="pb-2">
            <OperationStatements
              id={`delivery-${connecteur}-${operation.name}`}
              operation={operation}
              draft={draft}
              stored={stored}
              refused={refused}
              onChange={setDraft}
              onSave={() => void changer(statements)}
            />
          </td>
        </tr>
      )}
    </>
  );
}

/** The least a cap may be; the platform's ceiling is the API's to enforce, with its reason (S40-17). */
const MIN_RESULT_CAP = 1024;

/**
 * How much of one result of an operation the agent reads, in bytes (S40-17b). Empty returns it to the
 * platform's default; below 1024 is not sent.
 */
function ResultCap({
  id,
  operation,
  value,
  stored,
  onChange,
  onSubmit,
}: {
  id: string;
  operation: string;
  value: string;
  stored: number | null;
  onChange: (value: string) => void;
  onSubmit: (bytes: number | null) => void;
}) {
  const { t } = useMessages();
  const text = value.trim();
  const bytes = text === "" ? null : Number(text);
  const valid =
    bytes === null || (Number.isInteger(bytes) && bytes >= MIN_RESULT_CAP);
  return (
    <form
      className="flex items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (valid) onSubmit(bytes);
      }}
    >
      <label className="sr-only" htmlFor={id}>
        {t("admin.connectors.resultCapOf", { name: operation })}
      </label>
      <Input
        id={id}
        className="w-32"
        inputMode="numeric"
        placeholder={t("admin.connectors.platformDefault")}
        aria-invalid={!valid}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      <Button size="sm" type="submit" disabled={!valid || bytes === stored}>
        {t("admin.statements.set")}
      </Button>
      {!valid && (
        <span className="text-xs text-ink-muted">
          {t("admin.connectors.atLeastBytes", { min: MIN_RESULT_CAP })}
        </span>
      )}
    </form>
  );
}

/** The API's rule for a connector's name (`OrgConnectorCreate.name`): checked here, so it is said, not a bare 422. */
const CONNECTOR_NAME = /^[a-z][a-z0-9-]{1,62}$/;

/** Declare an instance: its type (those that expose operations first), its configuration, its secrets. */
function DeclareInstance({ org }: { org: string }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const guard = useEgressGuard();
  const types = useQuery({
    queryKey: ["connector-types"],
    queryFn: () => api.connectorTypes(),
  });
  const [nom, setNom] = useState("");
  // `?type=documents/sharepoint` preselects the type (the knowledge form links here).
  const [choix, setChoix] = useState(useSearchParams().get("type") ?? "");
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [secrets, setSecrets] = useState<Record<string, SecretDraft>>({});
  const [erreur, setErreur] = useState<string | null>(null);
  const [refused, setRefused] = useState<OutpostRefusal | null>(null);
  // A project's delivery tools are set in the project: they are not declared here.
  // The organisation's own model gateway is the one exception (S44-04).
  const candidats = (types.data ?? []).filter((ct) =>
    isOrgDeclarable(ct.kind, ct.type),
  );
  const families = [
    {
      titre: t("admin.connectors.business"),
      types: candidats.filter(
        (ct) => ct.kind !== "mcp" && ct.kind !== "gateway",
      ),
    },
    {
      titre: t("admin.connectors.mcp"),
      types: candidats.filter((ct) => ct.kind === "mcp"),
    },
    {
      titre: t("admin.connectors.modelGateway"),
      types: candidats.filter((ct) => ct.kind === "gateway"),
    },
  ].filter((famille) => famille.types.length > 0);
  const type = candidats.find((ct) => `${ct.kind}/${ct.type}` === choix);
  const schema = (type?.config_schema ?? {
    type: "object",
    properties: {},
  }) as JsonSchema;
  const illisibles = Object.values(secrets).filter(
    (draft) => problemOfDraft(draft) !== null,
  );
  const nameInvalid = nom !== "" && !CONNECTOR_NAME.test(nom);
  // A connector through the gateway needs one to go through (ADR 0105).
  const viaGateway = type?.type === "mcp-gateway";
  const gateway = useQuery({
    queryKey: ["mcp-gateway", org],
    queryFn: () => api.mcpGateway(org),
    enabled: viaGateway,
  });
  const noGateway =
    viaGateway &&
    (!gateway.data ||
      !gateway.data.gateway ||
      gateway.data.gateway.mode === "off");
  // A connector at an outpost (ADR 0149): its outpost and its alias are chosen, never typed as an address.
  const atOutpost = type?.type === OUTPOST_CONNECTOR_TYPE;
  async function declareInstance() {
    if (!type) return;
    setErreur(null);
    setRefused(null);
    try {
      await guard(
        (allow) =>
          api.createOrgConnector(org, {
            name: nom,
            type: type.type,
            kind: type.kind,
            config,
            // A connector at an outpost carries no secret, not even an empty one: its credential is the outpost's.
            ...(atOutpost ? {} : bodyOfDrafts(secrets)),
            ...egressFlag(allow),
          }),
        {
          gesture: t("admin.connectors.declareGesture", {
            type: type.type,
            name: nom,
          }),
          origin: `org-connector:${nom}`,
          reason: `the ${type.type} connector ${nom}`,
        },
      );
      setNom("");
      setChoix("");
      setConfig({});
      setSecrets({});
      await client.invalidateQueries({ queryKey: ["org-connectors", org] });
      if (atOutpost)
        await client.invalidateQueries({ queryKey: ["outposts", org] });
    } catch (cause) {
      // The declaration's refusals, as the API gives them: a 422 on the field it names, a 409 with its
      // code and the outpost's own words.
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
    <Card title={t("admin.connectors.declareTitle")} id="declare">
      {candidats.length === 0 ? (
        <p className="text-sm text-ink-muted">
          {richMessage(t("admin.connectors.noType"), { mcp: <code>mcp</code> })}
        </p>
      ) : (
        <form
          className="space-y-3 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            void declareInstance();
          }}
        >
          <div className="grid gap-3 md:grid-cols-2">
            <label className="space-y-1">
              <span className="text-xs text-ink-muted">
                {t("admin.groups.name")}
              </span>
              <Input
                className="w-full"
                value={nom}
                onChange={(e) => setNom(e.target.value)}
                placeholder="entra-acme"
                aria-invalid={nameInvalid}
                aria-describedby="declare-connector-name-rule"
              />
              <span
                id="declare-connector-name-rule"
                className={
                  nameInvalid ? "text-xs text-danger" : "text-xs text-ink-muted"
                }
              >
                {t("admin.connectors.nameRule")}
              </span>
            </label>
            <label className="space-y-1">
              <span className="text-xs text-ink-muted">
                {t("admin.connectors.type")}
              </span>
              <Select
                className="w-full"
                value={choix}
                onChange={(e) => {
                  setChoix(e.target.value);
                  setConfig({});
                  setSecrets({});
                  setRefused(null);
                }}
              >
                <option value="">—</option>
                {families.map((famille) => (
                  <optgroup key={famille.titre} label={famille.titre}>
                    {famille.types.map((ct) => (
                      <option
                        key={`${ct.kind}/${ct.type}`}
                        value={`${ct.kind}/${ct.type}`}
                      >
                        {ct.display} — {kindLabel(ct.kind)}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </Select>
            </label>
          </div>
          {type && (
            <div className="flex items-center gap-2">
              <ProcedurePanel
                target={connectorTarget(type.kind, type.type)}
                preset={
                  type.kind === "mcp" ? presetOfMcpUrl(config.url) : undefined
                }
              />
            </div>
          )}
          {type &&
            (atOutpost ? (
              <OutpostConnectorFields
                org={org}
                schema={schema}
                value={config}
                onChange={(next) => {
                  setRefused(null);
                  setConfig(next);
                }}
                errors={refused?.fields}
              />
            ) : (
              <SchemaForm
                schema={schema}
                value={config}
                onChange={setConfig}
                connectorType={webSearchType(type.kind, type.type)}
              />
            ))}
          {/* No secret at an outpost: its credential is the outpost's, in its policy file (ADR 0147 §7). */}
          {(atOutpost ? [] : (type?.secret_fields ?? [])).map((field) => (
            <SecretField
              key={field}
              field={field}
              draft={secrets[field] ?? EMPTY_DRAFT}
              onChange={(draft) => setSecrets({ ...secrets, [field]: draft })}
            />
          ))}
          {noGateway && !gateway.isPending && (
            <ErrorNote>
              {richMessage(t("admin.connectors.gatewayFirst"), {
                link: (
                  <Link href="/admin" className="underline">
                    {t("admin.layout.title")}
                  </Link>
                ),
              })}
            </ErrorNote>
          )}
          {erreur && <ErrorNote>{erreur}</ErrorNote>}
          {refused && !refused.fields && <RefusalNote refusal={refused} />}
          <Button
            type="submit"
            tone="accent"
            disabled={
              noGateway ||
              (atOutpost &&
                Object.keys(outpostConfigProblems(config, schema)).length >
                  0) ||
              !nom ||
              nameInvalid ||
              !type ||
              missingFields(schema, config).length > 0 ||
              illisibles.length > 0 ||
              dataHandlingProblems(type.type, config.data_handling).length > 0
            }
          >
            {t("admin.accounts.declare")}
          </Button>
        </form>
      )}
    </Card>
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

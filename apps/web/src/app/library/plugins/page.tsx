// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import {
  Alert,
  Badge,
  Card,
  Code,
  Empty,
  ErrorNote,
  ReadState,
  Select,
} from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import {
  Gesture,
  OutcomeNote,
  installedPluginHref,
  why,
  type Outcome,
} from "@/components/plugins/installed-plugin";
import { api } from "@/lib/api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import {
  admissibleVersions,
  CONTENT_KINDS,
  contentKindLabel,
  installedOf,
  isOrgAdmin,
  isPending,
  notAdmin,
  shortDigest,
  trustLabel,
} from "@/lib/plugins";
import { useSession } from "@/lib/session";
import { useMessages } from "@/lib/i18n";
import { rich } from "@/components/assistants/rich";
import type {
  InstalledPlugin,
  PluginApproval,
  PluginContents,
  PluginSource,
  PluginSourceEntry,
} from "@/lib/types";

/**
 * Library → Plugins (S43-08, ADR 0093): the sources the deployment declares and what their indexes
 * offer, the plugins installed in the organisation as a table whose rows open each plugin's page (rule A,
 * ADR 0265), and the installs that wait
 * for a second administrator (ADR 0050). Every member reads; installing, upgrading, uninstalling and
 * approving are an organisation administrator's (ADR 0074), and the API refuses the administrator who
 * asked their own approval.
 */
export default function PluginsPage() {
  const { t } = useMessages();
  const { org, me } = useSession();
  const client = useQueryClient();
  const admin = isOrgAdmin(me, org);
  const installed = useQuery({
    queryKey: ["plugins", org],
    queryFn: () => api.plugins(org),
  });
  const sources = useQuery({
    queryKey: ["plugin-sources", org],
    queryFn: () => api.pluginSources(org),
  });
  const approvals = useQuery({
    queryKey: ["plugin-approvals", org],
    queryFn: () => api.pluginApprovals(org),
  });
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [uninstalls, setUninstalls] = useState<BulkOutcome | null>(null);

  async function refresh() {
    await Promise.all(
      [
        "plugins",
        "plugin-sources",
        "plugin-approvals",
        "plugin-profiles",
        "plugin-instances",
        "org-connectors",
      ].map((key) => client.invalidateQueries({ queryKey: [key, org] })),
    );
  }
  async function done(next: Outcome) {
    setUninstalls(null);
    setOutcome(next);
    await refresh();
  }
  async function settleUninstalls(result: BulkOutcome) {
    setOutcome(null);
    setUninstalls(result);
    await refresh();
  }

  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);
  async function checkUpdates() {
    setCheckError(null);
    setChecking(true);
    try {
      const fresh = await api.checkPluginUpdates(org);
      client.setQueryData(["plugins", org], fresh);
      await client.invalidateQueries({ queryKey: ["plugin-sources", org] });
      setOutcome({
        kind: "checked",
        updates: fresh.items.flatMap((p) =>
          p.latest ? [{ name: p.name, latest: p.latest }] : [],
        ),
      });
    } catch (cause) {
      setCheckError(why(cause, t));
    } finally {
      setChecking(false);
    }
  }

  const items = installed.data?.items ?? [];
  const waiting = (approvals.data?.items ?? []).filter(
    (a) => a.status === "pending",
  );
  const decided = (approvals.data?.items ?? []).filter(
    (a) => a.status !== "pending",
  );
  return (
    <div className="space-y-6">
      <OrgPageHeader title={t("assistants.plugins.title")} />
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("assistants.plugins.intro")}
      </p>
      {!admin && (
        <p
          id="plugins-not-admin"
          className="max-w-3xl text-sm text-ink-muted"
          data-testid="plugins-rights"
        >
          {notAdmin()}
        </p>
      )}
      {outcome && <OutcomeNote outcome={outcome} />}

      <section className="space-y-3" aria-labelledby="plugins-installed">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="plugins-installed" className="text-lg font-semibold">
            {t("assistants.plugins.installedTitle", { count: items.length })}
          </h2>
          <Gesture
            admin={admin}
            busy={checking}
            onClick={() => void checkUpdates()}
          >
            <RefreshCw
              aria-hidden
              className={`h-4 w-4${checking ? " animate-spin" : ""}`}
            />
            {checking
              ? t("assistants.plugins.checking")
              : t("assistants.plugins.check")}
          </Gesture>
        </div>
        <p className="max-w-3xl text-xs text-ink-muted">
          {t("assistants.plugins.checkNote")}
        </p>
        {checkError && <ErrorNote>{checkError}</ErrorNote>}
        {installed.data === undefined && !installed.error ? (
          <PluginsSkeleton label={t("assistants.plugins.installedReading")} />
        ) : (
          <ReadState
            lecture={installed}
            quoi={t("assistants.plugins.installedReading")}
          />
        )}
        {installed.data && (
          <InstalledTable
            org={org}
            items={items}
            admin={admin}
            onUninstalled={settleUninstalls}
          />
        )}
        {uninstalls && (
          <BulkOutcomeNote outcome={uninstalls} testId="plugins-bulk-outcome" />
        )}
      </section>

      <section className="space-y-3" aria-labelledby="plugins-approvals">
        <h2 id="plugins-approvals" className="text-lg font-semibold">
          {t("assistants.plugins.waitingTitle", { count: waiting.length })}
        </h2>
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("assistants.plugins.waitingIntro")}
        </p>
        <ReadState
          lecture={approvals}
          quoi={t("assistants.plugins.approvalsReading")}
        />
        {approvals.data &&
          (waiting.length === 0 ? (
            <p className="text-sm text-ink-muted">
              {t("assistants.plugins.nothingWaits")}
            </p>
          ) : (
            <ul className="space-y-2">
              {waiting.map((approval) => (
                <ApprovalRow
                  key={approval.id}
                  org={org}
                  approval={approval}
                  admin={admin}
                  me={me?.email}
                  onDone={done}
                />
              ))}
            </ul>
          ))}
        {decided.length > 0 && (
          <details className="text-sm">
            <summary className="cursor-pointer text-ink-muted">
              {t("assistants.plugins.approvedEarlier", {
                count: decided.length,
              })}
            </summary>
            <ul className="mt-2 space-y-1" data-testid="approvals-decided">
              {decided.map((a) => (
                <li key={a.id}>
                  <span data-verbatim>{a.name}</span>{" "}
                  {t("assistants.plugins.approvedBy", {
                    version: a.version,
                    action: a.action,
                    by: a.decided_by ?? "?",
                  })}
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>

      <section className="space-y-3" aria-labelledby="plugins-sources">
        <h2 id="plugins-sources" className="text-lg font-semibold">
          {t("assistants.plugins.sources")}
        </h2>
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("assistants.plugins.sourcesIntro")}
        </p>
        {sources.data === undefined && !sources.error ? (
          <PluginsSkeleton
            label={t("assistants.plugins.sourcesReading")}
            rows={2}
          />
        ) : (
          <ReadState
            lecture={sources}
            quoi={t("assistants.plugins.sourcesReading")}
          />
        )}
        {sources.data &&
          (sources.data.sources.length === 0 ? (
            <Empty title={t("assistants.plugins.noSourceTitle")}>
              {t("assistants.plugins.noSource")}
            </Empty>
          ) : (
            sources.data.sources.map((source) => (
              <SourceCard
                key={source.name}
                org={org}
                source={source}
                admin={admin}
                installed={items}
                onDone={done}
              />
            ))
          ))}
      </section>
    </div>
  );
}

/** How many of each kind a plugin brought, as a person reads it: "Agents 2 · Skills 1". */
function contentsSummary(contents: PluginContents): string {
  return CONTENT_KINDS.filter(({ key }) => contents[key].length > 0)
    .map(({ key }) => `${contentKindLabel(key)} ${contents[key].length}`)
    .join(" · ");
}

const contentsCount = (contents: PluginContents) =>
  CONTENT_KINDS.reduce((n, { key }) => n + contents[key].length, 0);

/**
 * The installed plugins as the console's table (rule A, ADR 0265): search, sortable columns, pages, a row
 * opening the plugin's own page (what it brought, its servers and instances, upgrade, uninstall), and
 * Uninstall on the ticked ones for an administrator, confirmed first. A plugin is installed from the
 * sources below, so the table has no Create button.
 */
function InstalledTable({
  org,
  items,
  admin,
  onUninstalled,
}: {
  org: string;
  items: InstalledPlugin[];
  admin: boolean;
  onUninstalled: (result: BulkOutcome) => Promise<void>;
}) {
  const { t } = useMessages();
  const columns: DataColumn<InstalledPlugin>[] = [
    {
      key: "name",
      header: t("assistants.install.plugin"),
      cell: (plugin) => (
        <span className="flex flex-col">
          <span data-verbatim>{plugin.name}</span>
          {plugin.description && (
            <span className="text-xs font-normal text-ink-muted" data-verbatim>
              {plugin.description}
            </span>
          )}
        </span>
      ),
      sortValue: (plugin) => plugin.name,
    },
    {
      key: "version",
      header: t("agents.definition.version"),
      cell: (plugin) => (
        <span className="flex flex-wrap items-center gap-1.5">
          <span className="font-mono">{plugin.version}</span>
          {plugin.latest && (
            <Badge tone="warn">
              {t("assistants.plugins.latest", { version: plugin.latest })}
            </Badge>
          )}
        </span>
      ),
      sortValue: (plugin) => (plugin.latest ? `0 ${plugin.name}` : `1 ${plugin.name}`),
    },
    {
      key: "source",
      header: t("assistants.plugins.source"),
      cell: (plugin) => (
        <span className="flex flex-wrap items-center gap-1.5 text-xs">
          <span data-verbatim>{plugin.source}</span>
          {plugin.default && (
            <Badge tone="accent">{t("assistants.plugins.default")}</Badge>
          )}
        </span>
      ),
      sortValue: (plugin) => plugin.source,
    },
    {
      key: "publisher",
      header: t("assistants.plugins.publisher"),
      className: "text-xs",
      cell: (plugin) => (
        <span data-verbatim>
          {plugin.publisher} · {plugin.license}
        </span>
      ),
      sortValue: (plugin) => plugin.publisher,
    },
    {
      key: "contents",
      header: t("assistants.plugins.brought"),
      className: "text-xs",
      cell: (plugin) =>
        contentsCount(plugin.contents) === 0 ? (
          <span className="text-ink-muted">
            {t("assistants.plugins.broughtNothing")}
          </span>
        ) : (
          contentsSummary(plugin.contents)
        ),
      sortValue: (plugin) => contentsCount(plugin.contents),
    },
    {
      key: "installed",
      header: t("assistants.plugins.installed"),
      className: "text-xs",
      cell: (plugin) =>
        t("assistants.plugins.installedBy", {
          date: plugin.installed_at.slice(0, 10),
          by: plugin.installed_by ?? t("assistants.plugins.thePlatform"),
        }),
      sortValue: (plugin) => plugin.installed_at,
    },
  ];
  const bulkActions: BulkAction<InstalledPlugin>[] = [
    {
      key: "uninstall",
      label: t("assistants.plugins.uninstall"),
      tone: "danger",
      // An organisation administrator's gesture (ADR 0074), as on the plugin's page.
      disabled: () => !admin,
      confirm: (rows) =>
        t("assistants.plugins.uninstallMany", {
          n: rows.length,
          names: rows.map((p) => `${p.name} ${p.version}`).join(", "),
        }),
      run: async (rows) =>
        onUninstalled(
          await onEach(
            rows,
            (plugin) => plugin.name,
            (plugin) => api.uninstallPlugin(org, plugin.name),
          ),
        ),
    },
  ];
  return (
    <DataTable
      rows={items}
      columns={columns}
      rowKey={(plugin) => plugin.name}
      searchText={(plugin) =>
        [
          plugin.name,
          plugin.description ?? "",
          plugin.source,
          plugin.publisher,
          plugin.license,
          ...CONTENT_KINDS.flatMap(({ key }) => plugin.contents[key]),
        ].join(" ")
      }
      searchPlaceholder={t("assistants.plugins.searchInstalled")}
      rowHref={(plugin) => installedPluginHref(plugin.name)}
      bulkActions={bulkActions}
      caption={t("assistants.plugins.installedTitle", { count: items.length })}
      testId="installed-plugins"
      rowTestId={(plugin) => `installed-${plugin.name}`}
      initialSort={{ key: "name", direction: "asc" }}
      empty={
        <>
          <strong className="block">{t("assistants.plugins.noneTitle")}</strong>
          {t("assistants.plugins.none")}
        </>
      }
    />
  );
}

/**
 * The shape of a list of plugins while it is read: cards, not a sentence (OR-1204-13). The installed list
 * answered after seconds on a real deployment, and a single grey line read as an empty page.
 */
function PluginsSkeleton({ label, rows = 3 }: { label: string; rows?: number }) {
  return (
    <ul
      className="space-y-3"
      aria-busy="true"
      aria-label={label}
      data-testid="plugins-skeleton"
    >
      {Array.from({ length: rows }, (_, n) => (
        <li
          key={n}
          className="raised space-y-3 rounded-md border border-line p-4 motion-safe:animate-pulse"
        >
          <div className="h-5 w-1/3 rounded bg-surface-muted" />
          <div className="h-3 w-full rounded bg-surface-muted" />
          <div className="h-3 w-2/3 rounded bg-surface-muted" />
        </li>
      ))}
    </ul>
  );
}

function ApprovalRow({
  org,
  approval,
  admin,
  me,
  onDone,
}: {
  org: string;
  approval: PluginApproval;
  admin: boolean;
  me: string | undefined;
  onDone: (outcome: Outcome) => Promise<void>;
}) {
  const { t } = useMessages();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mine = !!me && approval.requested_by === me;
  async function approve() {
    setError(null);
    setBusy(true);
    try {
      await onDone({
        kind: "approved",
        approval: await api.approvePlugin(org, approval.id),
      });
    } catch (cause) {
      setError(why(cause, t));
    } finally {
      setBusy(false);
    }
  }
  return (
    <li
      className="space-y-2 rounded border border-line p-3 text-sm"
      data-testid={`approval-${approval.id}`}
    >
      <p>
        <strong data-verbatim>{approval.name}</strong>{" "}
        {t("assistants.plugins.approvalLine", {
          version: approval.version,
          action: approval.action,
          source: approval.source,
        })}{" "}
        <Code title={approval.digest}>{shortDigest(approval.digest)}</Code>
        {approval.default && (
          <>
            {" "}
            <Badge tone="accent">{t("assistants.plugins.default")}</Badge>
          </>
        )}
      </p>
      <p className="text-ink-muted">
        {rich(
          t("assistants.plugins.askedBy", {
            by: approval.requested_by ?? t("assistants.plugins.thePlatform"),
            date: approval.created_at.slice(0, 10),
          }),
          { reason: <span data-verbatim>{approval.reason}</span> },
        )}
      </p>
      {mine && (
        <p className="text-xs text-ink-muted">
          {t("assistants.plugins.youAsked")}
        </p>
      )}
      <Gesture
        admin={admin}
        tone="primary"
        busy={busy}
        onClick={() => void approve()}
      >
        {busy
          ? t("assistants.plugins.approving")
          : t("assistants.plugins.approve")}
      </Gesture>
      {error && <ErrorNote>{error}</ErrorNote>}
    </li>
  );
}

function SourceCard({
  org,
  source,
  admin,
  installed,
  onDone,
}: {
  org: string;
  source: PluginSource;
  admin: boolean;
  installed: InstalledPlugin[];
  onDone: (outcome: Outcome) => Promise<void>;
}) {
  const { t } = useMessages();
  return (
    <Card
      title={
        <h3 className="text-sm font-semibold" data-verbatim>
          {source.name}
        </h3>
      }
      data-testid={`source-${source.name}`}
    >
      <div className="space-y-3 text-sm">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
          <dt className="text-ink-muted">{t("assistants.plugins.index")}</dt>
          <dd className="break-all">
            <Code>{source.index}</Code>
          </dd>
          <dt className="text-ink-muted">{t("assistants.plugins.trust")}</dt>
          <dd data-testid={`trust-${source.name}`}>
            <Badge tone="neutral">{source.trust.mode}</Badge>{" "}
            {trustLabel(source.trust)}
          </dd>
        </dl>
        {source.error ? (
          <Alert tone="danger" title={t("assistants.plugins.indexError")}>
            {source.error}
          </Alert>
        ) : source.plugins.length === 0 ? (
          <p className="text-ink-muted">{t("assistants.plugins.noPlugin")}</p>
        ) : (
          <ul className="space-y-2">
            {source.plugins.map((entry) => (
              <SourceEntry
                key={entry.name}
                org={org}
                source={source.name}
                entry={entry}
                admin={admin}
                installed={installedOf(installed, entry.name)}
                onDone={onDone}
              />
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function SourceEntry({
  org,
  source,
  entry,
  admin,
  installed,
  onDone,
}: {
  org: string;
  source: string;
  entry: PluginSourceEntry;
  admin: boolean;
  installed: InstalledPlugin | undefined;
  onDone: (outcome: Outcome) => Promise<void>;
}) {
  const { t } = useMessages();
  const choices = admissibleVersions(entry);
  const [version, setVersion] = useState(choices[0] ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = `entry-${source}-${entry.name}`;
  const reason = installed
    ? t("assistants.plugins.installedFrom", {
        version: installed.version,
        from:
          installed.source !== source
            ? t("assistants.plugins.fromSource", { source: installed.source })
            : "",
      })
    : choices.length === 0
      ? t("assistants.plugins.noVersion")
      : null;
  async function install() {
    setError(null);
    setBusy(true);
    try {
      const answer = await api.installPlugin(org, {
        source,
        name: entry.name,
        version,
      });
      if (isPending(answer))
        await onDone({
          kind: "pending",
          name: entry.name,
          version,
          pending: answer,
        });
      else
        await onDone({
          kind: "installed",
          name: answer.name,
          version: answer.version,
        });
    } catch (cause) {
      setError(why(cause, t));
    } finally {
      setBusy(false);
    }
  }
  return (
    <li className="space-y-2 rounded border border-line p-3" data-testid={id}>
      <p>
        <strong data-verbatim>{entry.name}</strong>
        {installed && (
          <>
            {" "}
            <Badge tone="ok">
              {t("assistants.plugins.installedVersion", {
                version: installed.version,
              })}
            </Badge>
          </>
        )}
      </p>
      {entry.description && (
        <p className="text-ink-muted" data-verbatim>
          {entry.description}
        </p>
      )}
      <p className="text-xs text-ink-muted">
        {t("assistants.plugins.versions")}{" "}
        {entry.versions.map((v, index) => (
          <span key={v.version}>
            {index > 0 && ", "}
            <span
              className={v.admissible ? undefined : "line-through"}
              title={t("assistants.plugins.core", { core: v.core })}
            >
              {v.version}
            </span>
            {!v.admissible &&
              t("assistants.plugins.needsCore", { core: v.core })}
          </span>
        ))}
      </p>
      {!installed && choices.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-xs">
            <span className="text-ink-muted">
              {t("assistants.plugins.version")}
            </span>
            <Select
              value={version}
              onChange={(event) => setVersion(event.target.value)}
              disabled={!admin}
            >
              {choices.map((v) => (
                <option key={v} value={v}>
                  {v}
                </option>
              ))}
            </Select>
          </label>
          <Gesture
            admin={admin}
            tone="accent"
            busy={busy || !version}
            onClick={() => void install()}
          >
            {busy
              ? t("assistants.plugins.installing")
              : t("assistants.plugins.install")}
          </Gesture>
        </div>
      )}
      {reason && <p className="text-xs text-ink-muted">{reason}</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
    </li>
  );
}

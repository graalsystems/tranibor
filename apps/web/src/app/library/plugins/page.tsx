// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { rich } from "@/components/assistants/rich";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { OrgPageHeader } from "@/components/org-page-header";
import {
  Gesture,
  HeldAgents,
  OutcomeNote,
  usePluginsRefresh,
  why,
  type Outcome,
} from "@/components/plugins/installed-plugin";
import {
  PluginStatus,
  PluginsSkeleton,
} from "@/components/plugins/plugin-view";
import {
  Alert,
  Badge,
  buttonClasses,
  Code,
  Empty,
  ErrorNote,
  ReadState,
  Select,
} from "@/components/ui";
import { api } from "@/lib/api";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  CONTENT_KINDS,
  contentsCount,
  contentsOf,
  contentsSummary,
  filterOf,
  inFilter,
  installOffer,
  isOrgAdmin,
  isPending,
  newestOffered,
  notAdmin,
  pendingReason,
  PLUGIN_FILTERS,
  pluginHref,
  pluginRows,
  pluginsListHref,
  requiredRefusalText,
  statusRank,
  trustLabel,
  type PluginFilter,
  type PluginRow,
} from "@/lib/plugins";
import { useSession } from "@/lib/session";
import type { PluginHeldAgent, PluginSource } from "@/lib/types";

/**
 * Library → Plugins (S43-08, ADR 0093; OR-1209-plugins): one table with a row per plugin of the
 * organisation, installed or not, whatever the sources the deployment declares offer and whatever waits for
 * a second administrator (ADR 0050). Search, filters kept in the address, sortable columns and pages; a row
 * opens the plugin's own page (rule A, ADR 0265). Install, Upgrade and Uninstall act on the ticked rows for
 * an organisation administrator (ADR 0074), each confirmed first, and a request that waits for a second
 * administrator is reported per plugin, never counted as done. Approving stays one request at a time, on the
 * plugin's page: the second administrator reads each reason and digest (ADR 0050). There is no Create
 * button: a plugin is published to a source, never created in the console.
 */
/** A bulk gesture's refusal about required plugins, in the console's language (S102-20); any other as is. */
function saidInTheConsolesLanguage(cause: unknown): never {
  const text = requiredRefusalText(cause);
  throw text ? new Error(text) : cause;
}

export default function PluginsPage() {
  return (
    <Suspense>
      <Plugins />
    </Suspense>
  );
}

const FILTER_LABEL: Record<PluginFilter, MessageKey> = {
  all: "assistants.plugins.filterAll",
  installed: "assistants.plugins.filterInstalled",
  updates: "assistants.plugins.filterUpdates",
  waiting: "assistants.plugins.filterWaiting",
  available: "assistants.plugins.filterAvailable",
};

/** What a bulk gesture answered: the outcome, and the requests a second administrator must approve. */
interface Bulk {
  outcome: BulkOutcome;
  waiting: { name: string; version: string; reason: string }[];
  held: PluginHeldAgent[];
}

function Plugins() {
  const { t } = useMessages();
  const { org, me } = useSession();
  const client = useQueryClient();
  const router = useRouter();
  const query = useSearchParams();
  const status = filterOf(query.get("status"));
  const source = query.get("source") ?? "";
  const admin = isOrgAdmin(me, org);
  const refresh = usePluginsRefresh(org);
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
  const [bulk, setBulk] = useState<Bulk | null>(null);

  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);
  async function checkUpdates() {
    setCheckError(null);
    setBulk(null);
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

  /**
   * Runs a gesture on each ticked row. A 202 is not a success: the gesture pushes what waits into
   * `waiting`, and the done count leaves it out. The previous outcome is cleared first.
   */
  async function settle(
    rows: PluginRow[],
    gesture: (
      row: PluginRow,
      waiting: Bulk["waiting"],
      held: Bulk["held"],
    ) => Promise<unknown>,
  ) {
    setOutcome(null);
    setBulk(null);
    const waiting: Bulk["waiting"] = [];
    const held: Bulk["held"] = [];
    const result = await onEach(
      rows,
      (row) => row.name,
      (row) => gesture(row, waiting, held),
    );
    setBulk({
      outcome: { ...result, done: result.done - waiting.length },
      waiting,
      held,
    });
    await refresh();
  }

  const all = installed.data
    ? pluginRows(
        installed.data.items,
        sources.data?.sources,
        approvals.data?.items ?? [],
      )
    : [];
  const ofSource = source
    ? all.filter(
        (row) =>
          row.installed?.source === source ||
          row.offers.some((o) => o.source === source),
      )
    : all;
  const rows = ofSource.filter((row) => inFilter(row, status));
  const count = (f: PluginFilter) =>
    ofSource.filter((row) => inFilter(row, f)).length;

  const columns: DataColumn<PluginRow>[] = [
    {
      key: "name",
      header: t("assistants.install.plugin"),
      cell: (row) => (
        <span className="flex flex-col">
          <span data-verbatim>{row.name}</span>
          {row.description && (
            <span className="text-xs font-normal text-ink-muted" data-verbatim>
              {row.description}
            </span>
          )}
        </span>
      ),
      sortValue: (row) => row.name,
    },
    {
      key: "status",
      header: t("assistants.plugins.status"),
      cell: (row) => <PluginStatus row={row} />,
      sortValue: (row) => `${statusRank(row)} ${row.name}`,
    },
    {
      key: "version",
      header: t("agents.definition.version"),
      cell: (row) =>
        row.installed ? (
          <span className="font-mono" data-verbatim>
            {row.installed.version}
          </span>
        ) : (
          <span className="text-ink-muted">—</span>
        ),
      sortValue: (row) => row.installed?.version,
    },
    {
      key: "offered",
      header: t("assistants.plugins.offeredVersion"),
      className: "text-xs",
      cell: (row) =>
        newestOffered(row) ? (
          <span className="font-mono" data-verbatim>
            {newestOffered(row)}
          </span>
        ) : (
          <span className="text-ink-muted">—</span>
        ),
      sortValue: (row) => newestOffered(row),
    },
    {
      key: "source",
      header: t("assistants.plugins.source"),
      className: "text-xs",
      cell: (row) => {
        const names = row.installed
          ? row.installed.source
          : row.offers.map((o) => o.source).join(", ");
        return names ? (
          <span data-verbatim>{names}</span>
        ) : (
          <span className="text-ink-muted">—</span>
        );
      },
      sortValue: (row) =>
        row.installed?.source ?? row.offers.map((o) => o.source).join(", "),
    },
    {
      key: "publisher",
      header: t("assistants.plugins.publisher"),
      className: "text-xs",
      cell: (row) =>
        row.installed ? (
          <span data-verbatim>
            {row.installed.publisher} · {row.installed.license}
          </span>
        ) : (
          <span className="text-ink-muted">—</span>
        ),
      sortValue: (row) => row.installed?.publisher,
    },
    {
      key: "contents",
      header: t("assistants.plugins.brought"),
      className: "text-xs",
      cell: (row) =>
        !row.installed ? (
          <span className="text-ink-muted">—</span>
        ) : contentsCount(row.installed.contents) === 0 ? (
          <span className="text-ink-muted">
            {t("assistants.plugins.broughtNothing")}
          </span>
        ) : (
          contentsSummary(row.installed.contents)
        ),
      sortValue: (row) =>
        row.installed ? contentsCount(row.installed.contents) : null,
    },
    {
      key: "installed",
      header: t("assistants.plugins.installed"),
      className: "text-xs",
      cell: (row) =>
        row.installed ? (
          t("assistants.plugins.installedBy", {
            date: row.installed.installed_at.slice(0, 10),
            by:
              row.installed.installed_by ?? t("assistants.plugins.thePlatform"),
          })
        ) : (
          <span className="text-ink-muted">—</span>
        ),
      sortValue: (row) => row.installed?.installed_at,
    },
  ];

  // Every gesture below is an organisation administrator's (ADR 0074), as on the plugin's page.
  const bulkActions: BulkAction<PluginRow>[] = [
    {
      key: "install",
      label: t("assistants.plugins.install"),
      disabled: (chosen) =>
        !admin ||
        chosen.some(
          (row) =>
            row.installed || row.pending.length > 0 || !installOffer(row),
        ),
      confirm: (chosen) =>
        t("assistants.plugins.installMany", {
          n: chosen.length,
          names: chosen
            .map((row) => {
              const offer = installOffer(row);
              return `${row.name} ${offer?.version ?? ""} (${offer?.source ?? ""})`;
            })
            .join(", "),
        }),
      run: (chosen) =>
        settle(chosen, async (row, waiting) => {
          const offer = installOffer(row);
          if (!offer) throw new Error(t("assistants.plugins.noOffer"));
          const answer = await api
            .installPlugin(org, {
              source: offer.source,
              name: row.name,
              version: offer.version,
            })
            .catch(saidInTheConsolesLanguage);
          if (isPending(answer))
            waiting.push({
              name: row.name,
              version: offer.version,
              reason: pendingReason(answer),
            });
        }),
    },
    {
      key: "upgrade",
      label: t("assistants.plugins.upgrade"),
      disabled: (chosen) =>
        !admin || chosen.some((row) => !row.installed?.latest),
      confirm: (chosen) =>
        t("assistants.plugins.upgradeMany", {
          n: chosen.length,
          names: chosen
            .map(
              (row) =>
                `${row.name} ${row.installed?.version ?? ""} → ${row.installed?.latest ?? ""}`,
            )
            .join(", "),
        }),
      run: (chosen) =>
        settle(chosen, async (row, waiting, held) => {
          const latest = row.installed?.latest;
          if (!latest) throw new Error(t("assistants.plugins.noOffer"));
          const answer = await api
            .upgradePlugin(org, row.name, { version: latest })
            .catch(saidInTheConsolesLanguage);
          if (isPending(answer))
            waiting.push({
              name: row.name,
              version: latest,
              reason: pendingReason(answer),
            });
          else held.push(...answer.held);
        }),
    },
    {
      key: "uninstall",
      label: t("assistants.plugins.uninstall"),
      tone: "danger",
      disabled: (chosen) => !admin || chosen.some((row) => !row.installed),
      confirm: (chosen) =>
        t("assistants.plugins.uninstallMany", {
          n: chosen.length,
          names: chosen
            .map((row) => `${row.name} ${row.installed?.version ?? ""}`)
            .join(", "),
        }),
      run: (chosen) =>
        settle(chosen, (row) => api.uninstallPlugin(org, row.name)),
    },
  ];

  function show(next: { status?: PluginFilter; source?: string }) {
    router.replace(
      pluginsListHref({ status, source: source || undefined, ...next }),
      { scroll: false },
    );
  }

  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("assistants.plugins.title")}
        actions={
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
        }
      />
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("assistants.plugins.intro")}
      </p>
      <p className="max-w-3xl text-xs text-ink-muted">
        {t("assistants.plugins.checkNote")}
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
      {checkError && <ErrorNote>{checkError}</ErrorNote>}
      {outcome && <OutcomeNote outcome={outcome} />}
      {bulk && (
        <div className="space-y-2">
          <BulkOutcomeNote
            outcome={bulk.outcome}
            testId="plugins-bulk-outcome"
          />
          {bulk.waiting.length > 0 && (
            <div data-testid="plugins-bulk-waiting">
              <Alert
                tone="warn"
                title={t("assistants.plugins.bulkWaitingTitle", {
                  count: bulk.waiting.length,
                })}
              >
                <ul className="space-y-1">
                  {bulk.waiting.map((w) => (
                    <li key={w.name}>
                      {rich(
                        t("assistants.plugins.bulkWaiting", {
                          plugin: `${w.name} ${w.version}`,
                        }),
                        { reason: <span data-verbatim>{w.reason}</span> },
                      )}
                    </li>
                  ))}
                </ul>
              </Alert>
            </div>
          )}
          <HeldAgents held={bulk.held} />
        </div>
      )}
      {sources.data?.sources
        .filter((s) => s.error)
        .map((s) => (
          <div key={s.name} data-testid={`source-error-${s.name}`}>
            <Alert tone="warn" title={t("assistants.plugins.indexError")}>
              {rich(t("assistants.plugins.sourceUnreadable"), {
                source: <strong data-verbatim>{s.name}</strong>,
                error: <span data-verbatim>{s.error}</span>,
              })}
            </Alert>
          </div>
        ))}

      {installed.data === undefined && !installed.error ? (
        <PluginsSkeleton label={t("assistants.plugins.installedReading")} />
      ) : (
        <ReadState
          lecture={installed}
          quoi={t("assistants.plugins.installedReading")}
        />
      )}
      {installed.data && (
        <div className="space-y-2">
          {sources.data === undefined && !sources.error && (
            <p
              className="text-xs text-ink-muted"
              aria-busy="true"
              data-testid="plugins-sources-reading"
            >
              {t("assistants.plugins.sourcesReadingNote")}
            </p>
          )}
          <DataTable
            rows={rows}
            columns={columns}
            rowKey={(row) => row.name}
            searchText={(row) =>
              [
                row.name,
                row.description ?? "",
                row.installed?.version ?? "",
                newestOffered(row),
                row.installed?.source ?? "",
                ...row.offers.map((o) => o.source),
                row.installed?.publisher ?? "",
                row.installed?.license ?? "",
                ...CONTENT_KINDS.flatMap(({ key }) =>
                  row.installed ? contentsOf(row.installed.contents, key) : [],
                ),
              ].join(" ")
            }
            searchPlaceholder={t("assistants.plugins.search")}
            rowHref={(row) => pluginHref(row.name)}
            bulkActions={bulkActions}
            caption={t("assistants.plugins.title")}
            testId="plugins-table"
            rowTestId={(row) => `plugin-${row.name}`}
            initialSort={{ key: "status", direction: "asc" }}
            toolbar={
              <>
                <div
                  role="group"
                  aria-label={t("assistants.plugins.filterLabel")}
                  className="flex flex-wrap gap-2"
                >
                  {PLUGIN_FILTERS.map((f) => (
                    <button
                      key={f}
                      type="button"
                      aria-pressed={status === f}
                      onClick={() => show({ status: f })}
                      className={buttonClasses(
                        status === f ? "primary" : "ghost",
                        "sm",
                      )}
                    >
                      {t(FILTER_LABEL[f], { count: count(f) })}
                    </button>
                  ))}
                </div>
                {sources.data && sources.data.sources.length > 0 && (
                  <Select
                    aria-label={t("assistants.plugins.sourceFilter")}
                    value={source}
                    onChange={(event) =>
                      show({ source: event.target.value || undefined })
                    }
                  >
                    <option value="">
                      {t("assistants.plugins.sourceAll")}
                    </option>
                    {sources.data.sources.map((s) => (
                      <option key={s.name} value={s.name}>
                        {s.name}
                      </option>
                    ))}
                  </Select>
                )}
              </>
            }
            empty={
              all.length === 0 ? (
                <>
                  <strong className="block">
                    {t("assistants.plugins.emptyTitle")}
                  </strong>
                  {t("assistants.plugins.empty")}
                </>
              ) : (
                t("assistants.plugins.noMatchFilter")
              )
            }
          />
        </div>
      )}

      <section className="space-y-3" aria-labelledby="plugins-sources">
        <h2 id="plugins-sources" className="text-lg font-semibold">
          {t("assistants.plugins.sources")}
        </h2>
        <p className="max-w-3xl text-sm text-ink-muted">
          {t("assistants.plugins.sourcesIntro")}
        </p>
        <ReadState
          lecture={sources}
          quoi={t("assistants.plugins.sourcesReading")}
        />
        {sources.data &&
          (sources.data.sources.length === 0 ? (
            <Empty title={t("assistants.plugins.noSourceTitle")}>
              {t("assistants.plugins.noSource")}
            </Empty>
          ) : (
            <SourcesTable sources={sources.data.sources} />
          ))}
      </section>
    </div>
  );
}

/**
 * The sources the deployment declares, as a table (rule A, ADR 0265): a row opens the list filtered on that
 * source. The operator declares them in the chart, so there is nothing to create here.
 */
function SourcesTable({ sources }: { sources: PluginSource[] }) {
  const { t } = useMessages();
  const columns: DataColumn<PluginSource>[] = [
    {
      key: "name",
      header: t("assistants.plugins.source"),
      cell: (s) => <span data-verbatim>{s.name}</span>,
      sortValue: (s) => s.name,
    },
    {
      key: "index",
      header: t("assistants.plugins.index"),
      className: "text-xs",
      cell: (s) => (
        <span className="break-all">
          <Code>{s.index}</Code>
        </span>
      ),
    },
    {
      key: "trust",
      header: t("assistants.plugins.trust"),
      className: "text-xs",
      cell: (s) => (
        <span data-testid={`trust-${s.name}`}>
          <Badge tone="neutral">{s.trust.mode}</Badge> {trustLabel(s.trust)}
        </span>
      ),
      sortValue: (s) => s.trust.mode,
    },
    {
      key: "offers",
      header: t("assistants.plugins.offersCount"),
      cell: (s) => s.plugins.length,
      sortValue: (s) => s.plugins.length,
    },
    {
      key: "state",
      header: t("assistants.plugins.sourceState"),
      className: "text-xs",
      cell: (s) =>
        s.error ? (
          <span className="text-danger-text" data-verbatim>
            {s.error}
          </span>
        ) : (
          t("assistants.plugins.sourceRead")
        ),
      sortValue: (s) => (s.error ? 1 : 0),
    },
  ];
  return (
    <DataTable
      rows={sources}
      columns={columns}
      rowKey={(s) => s.name}
      rowHref={(s) => pluginsListHref({ source: s.name })}
      caption={t("assistants.plugins.sources")}
      testId="plugin-sources"
      rowTestId={(s) => `source-${s.name}`}
      initialSort={{ key: "name", direction: "asc" }}
    />
  );
}

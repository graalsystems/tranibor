// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { OrgPageHeader } from "@/components/org-page-header";
import {
  Gesture,
  InstalledCard,
  missingRequired,
  OutcomeNote,
  RequiredPlugins,
  usePluginsRefresh,
  why,
  type Outcome,
} from "@/components/plugins/installed-plugin";
import { PluginRequest } from "@/components/plugins/plugin-request";
import { rich } from "@/components/assistants/rich";
import {
  Badge,
  buttonClasses,
  Code,
  Empty,
  ErrorNote,
  ReadState,
  Select,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  admissibleVersions,
  inFilter,
  isOrgAdmin,
  isPending,
  notAdmin,
  pendingReason,
  pluginRows,
  shortDigest,
  trustLabel,
  type PluginOffer,
  type PluginRow,
} from "@/lib/plugins";
import { useSession } from "@/lib/session";
import type {
  PluginApproval,
  PluginApprovalList,
  PluginRequirement,
  PluginSource,
} from "@/lib/types";

/**
 * One plugin's own page (rule A, ADR 0265, OR-1209-plugins), installed or not: the installs waiting for a
 * second administrator, what is installed (the card), and what each source offers, with the install. It
 * reads the same lists as the table of Library → Plugins, so a gesture here shows there at once.
 */
export function PluginView({ name }: { name: string }) {
  const { t } = useMessages();
  const { org, me } = useSession();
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
  const profiles = useQuery({
    queryKey: ["plugin-profiles", org],
    queryFn: () => api.pluginProfiles(org),
  });
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  async function done(next: Outcome) {
    setOutcome(next);
    await refresh();
  }

  const row = installed.data
    ? pluginRows(
        installed.data.items,
        sources.data?.sources,
        approvals.data?.items ?? [],
      ).find((r) => r.name === name)
    : undefined;
  const plugin = row?.installed;
  // What lets the caller approve their own request (ADR 0050, ADR 0322); absent from a server before it.
  const approveOwn = approvals.data?.approve_own ?? null;
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={
          <span data-verbatim>
            {plugin ? `${plugin.name} ${plugin.version}` : name}
          </span>
        }
        eyebrow={t("assistants.plugins.title")}
        description={
          row?.description ? (
            <span data-verbatim>{row.description}</span>
          ) : undefined
        }
        actions={
          <Link href="/library/plugins" className={buttonClasses("secondary")}>
            {t("assistants.plugins.allPlugins")}
          </Link>
        }
      />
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
      <ReadState
        lecture={installed}
        quoi={t("assistants.plugins.installedReading")}
      />
      {installed.data === undefined && !installed.error && <PluginsSkeleton />}
      {installed.data && !row && (
        <Empty>{t("assistants.plugins.unknown", { name })}</Empty>
      )}
      {row && (
        <>
          <p data-testid="plugin-status">
            <PluginStatus row={row} />
          </p>
          {row.pending.length > 0 && (
            <section className="space-y-3" aria-labelledby="plugin-waiting">
              <h2 id="plugin-waiting" className="text-lg font-semibold">
                {t(
                  approveOwn === "deployment"
                    ? "assistants.plugins.waitingTitleAny"
                    : "assistants.plugins.waitingTitle",
                  { count: row.pending.length },
                )}
              </h2>
              <p className="max-w-3xl text-sm text-ink-muted">
                {t(
                  approveOwn === "deployment"
                    ? "assistants.plugins.waitingIntroAny"
                    : "assistants.plugins.waitingIntro",
                )}
              </p>
              <ul className="space-y-2">
                {row.pending.map((approval) => (
                  <ApprovalRow
                    key={approval.id}
                    org={org}
                    approval={approval}
                    admin={admin}
                    me={me?.email}
                    approveOwn={approveOwn}
                    onDone={done}
                  />
                ))}
              </ul>
            </section>
          )}
          {plugin && (
            <section className="space-y-3" aria-labelledby="plugin-installed">
              <h2 id="plugin-installed" className="text-lg font-semibold">
                {t("assistants.plugins.installedSection")}
              </h2>
              <InstalledCard
                org={org}
                plugin={plugin}
                admin={admin}
                profiles={profiles.data?.items}
                onDone={done}
              />
            </section>
          )}
          <section className="space-y-3" aria-labelledby="plugin-offers">
            <h2 id="plugin-offers" className="text-lg font-semibold">
              {plugin
                ? t("assistants.plugins.versionsSection")
                : t("assistants.plugins.installSection")}
            </h2>
            {!plugin && (
              <PluginRequest
                org={org}
                name={row.name}
                available={inFilter(row, "available")}
              />
            )}
            {sources.data === undefined && !sources.error && (
              <PluginsSkeleton
                label={t("assistants.plugins.sourcesReading")}
                rows={1}
              />
            )}
            <ReadState
              lecture={sources}
              quoi={t("assistants.plugins.sourcesReading")}
            />
            {sources.data &&
              (row.offers.length === 0 ? (
                <p className="text-sm text-ink-muted">
                  {t("assistants.plugins.noOffer")}
                </p>
              ) : (
                <ul className="space-y-2">
                  {row.offers.map((offer) => (
                    <OfferBlock
                      key={offer.source}
                      org={org}
                      offer={offer}
                      source={sources.data.sources.find(
                        (s) => s.name === offer.source,
                      )}
                      admin={admin}
                      row={row}
                      onDone={done}
                    />
                  ))}
                </ul>
              ))}
          </section>
          {row.decided.length > 0 && (
            <details className="text-sm">
              <summary className="cursor-pointer text-ink-muted">
                {t("assistants.plugins.approvedEarlier", {
                  count: row.decided.length,
                })}
              </summary>
              <ul className="mt-2 space-y-1" data-testid="approvals-decided">
                {row.decided.map((a) => (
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
        </>
      )}
    </div>
  );
}

/** Where a plugin stands, as badges: installed or not, an update, a request waiting, the platform's own. */
export function PluginStatus({ row }: { row: PluginRow }) {
  const { t } = useMessages();
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {row.installed ? (
        <Badge tone="ok">{t("assistants.plugins.installed")}</Badge>
      ) : inFilter(row, "available") ? (
        <Badge tone="neutral">
          {t("assistants.plugins.statusNotInstalled")}
        </Badge>
      ) : (
        <Badge tone="neutral">{t("assistants.plugins.statusNoVersion")}</Badge>
      )}
      {row.installed?.latest && (
        <Badge tone="warn">
          {t("assistants.plugins.latest", { version: row.installed.latest })}
        </Badge>
      )}
      {row.pending.length > 0 && (
        <Badge tone="warn">{t("assistants.plugins.statusWaiting")}</Badge>
      )}
      {row.installed?.default && (
        <Badge tone="accent">{t("assistants.plugins.default")}</Badge>
      )}
    </span>
  );
}

/**
 * The shape of a list of plugins while it is read: cards, not a sentence (OR-1204-13). The installed list
 * answered after seconds on a real deployment, and a single grey line read as an empty page.
 */
export function PluginsSkeleton({
  label,
  rows = 3,
}: {
  label?: string;
  rows?: number;
}) {
  const { t } = useMessages();
  return (
    <ul
      className="space-y-3"
      aria-busy="true"
      aria-label={label ?? t("assistants.plugins.installedReading")}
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
  approveOwn,
  onDone,
}: {
  org: string;
  approval: PluginApproval;
  admin: boolean;
  me: string | undefined;
  approveOwn: PluginApprovalList["approve_own"];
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
          { reason: <span data-verbatim>{pendingReason(approval)}</span> },
        )}
      </p>
      {mine && (
        <p className="text-xs text-ink-muted">
          {t(
            approveOwn === "deployment"
              ? "assistants.plugins.youAskedDeployment"
              : approveOwn === "sole_admin"
                ? "assistants.plugins.youAskedSoleAdmin"
                : "assistants.plugins.youAsked",
          )}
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

/**
 * What one source offers of this plugin: its trust, its versions (those this core does not admit are
 * struck through) and, while the plugin is not installed, the version to install and the Install gesture.
 */
function OfferBlock({
  org,
  offer,
  source,
  admin,
  row,
  onDone,
}: {
  org: string;
  offer: PluginOffer;
  source: PluginSource | undefined;
  admin: boolean;
  row: PluginRow;
  onDone: (outcome: Outcome) => Promise<void>;
}) {
  const { t } = useMessages();
  const { entry } = offer;
  const installed = row.installed;
  const choices = admissibleVersions(entry);
  const [version, setVersion] = useState(choices[0] ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [required, setRequired] = useState<PluginRequirement[] | null>(null);
  const reason = installed
    ? t("assistants.plugins.installedFrom", {
        version: installed.version,
        from:
          installed.source !== offer.source
            ? t("assistants.plugins.fromSource", { source: installed.source })
            : "",
      })
    : choices.length === 0
      ? t("assistants.plugins.noVersion")
      : null;
  async function install(withRequired = false) {
    setError(null);
    setRequired(null);
    setBusy(true);
    try {
      const answer = await api.installPlugin(org, {
        source: offer.source,
        name: entry.name,
        version,
        ...(withRequired ? { with_required: true } : {}),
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
          alsoInstalled: answer.also_installed,
        });
    } catch (cause) {
      const missing = missingRequired(cause);
      if (missing) setRequired(missing);
      else setError(why(cause, t));
    } finally {
      setBusy(false);
    }
  }
  return (
    <li
      className="space-y-2 rounded border border-line p-3 text-sm"
      data-testid={`entry-${offer.source}-${entry.name}`}
    >
      <p>
        <strong data-verbatim>{offer.source}</strong>
        {source && (
          <>
            {" "}
            <span data-testid={`trust-${offer.source}`}>
              <Badge tone="neutral">{source.trust.mode}</Badge>{" "}
              <span className="text-xs text-ink-muted">
                {trustLabel(source.trust)}
              </span>
            </span>
          </>
        )}
      </p>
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
      {required && (
        <RequiredPlugins
          plugins={required}
          admin={admin}
          busy={busy}
          label={t("assistants.plugins.installWithRequired")}
          onConfirm={() => void install(true)}
        />
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </li>
  );
}

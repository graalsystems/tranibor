// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BadgeCheck,
  BookOpen,
  Bot,
  RefreshCw,
  ScrollText,
  ServerCog,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { Confirmation } from "@/components/confirmed-gesture";
import {
  Alert,
  Badge,
  Button,
  Card,
  Code,
  Empty,
  ErrorNote,
  Input,
  ReadState,
  Select,
} from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import { api } from "@/lib/api";
import {
  admissibleVersions,
  configureHref,
  CONTENT_KINDS,
  contentKindLabel,
  implementedBy,
  installedOf,
  INSTANCE_NAME,
  instanceNameHint,
  instanceState,
  isOrgAdmin,
  isPending,
  notAdmin,
  profileHref,
  profilesOf,
  shortDigest,
  trustLabel,
} from "@/lib/plugins";
import { useSession } from "@/lib/session";
import { useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { rich } from "@/components/assistants/rich";
import type {
  InstalledPlugin,
  PluginApproval,
  PluginContents,
  PluginInstallPending,
  PluginProfile,
  PluginServerInstance,
  PluginSource,
  PluginSourceEntry,
  PluginUninstallResult,
} from "@/lib/types";

/** The icon of each kind of content: the navigation's own (Agents, Skills, Workflows, MCP servers…). */
const KIND_ICONS: Record<keyof PluginContents, LucideIcon> = {
  agents: Bot,
  skills: BookOpen,
  templates: Workflow,
  evals: BadgeCheck,
  procedures: ScrollText,
  servers: ServerCog,
};

/** What the last gesture answered, said once at the top of the page. */
type Outcome =
  | { kind: "installed"; name: string; version: string }
  | {
      kind: "pending";
      name: string;
      version?: string;
      pending: PluginInstallPending;
    }
  | {
      kind: "upgraded";
      name: string;
      from: string;
      to: string;
      offered: string[];
    }
  | { kind: "uninstalled"; result: PluginUninstallResult }
  | { kind: "approved"; approval: PluginApproval }
  | { kind: "checked"; updates: { name: string; latest: string }[] };

const why = (cause: unknown, t: Translate) =>
  cause instanceof Error ? cause.message : t("assistants.plugins.refused");

/**
 * Library → Plugins (S43-08, ADR 0093): the sources the deployment declares and what their indexes
 * offer, the plugins installed in the organisation with what each brought, and the installs that wait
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
  const profiles = useQuery({
    queryKey: ["plugin-profiles", org],
    queryFn: () => api.pluginProfiles(org),
  });
  const [outcome, setOutcome] = useState<Outcome | null>(null);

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
    setOutcome(next);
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
        {installed.data &&
          (items.length === 0 ? (
            <Empty title={t("assistants.plugins.noneTitle")}>
              {t("assistants.plugins.none")}
            </Empty>
          ) : (
            items.map((plugin) => (
              <InstalledCard
                key={plugin.name}
                org={org}
                plugin={plugin}
                admin={admin}
                profiles={profiles.data?.items}
                onDone={done}
              />
            ))
          ))}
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

function OutcomeNote({ outcome }: { outcome: Outcome }) {
  const { t } = useMessages();
  if (outcome.kind === "pending") {
    return (
      <Alert tone="warn" title={t("assistants.plugins.pendingTitle")}>
        <span data-testid="outcome-pending">
          {rich(
            t("assistants.plugins.pending", {
              plugin: `${outcome.name}${outcome.version ? ` ${outcome.version}` : ""}`,
            }),
            { reason: <span data-verbatim>{outcome.pending.reason}</span> },
          )}
        </span>
      </Alert>
    );
  }
  if (outcome.kind === "installed") {
    return (
      <Alert tone="ok" title={t("assistants.plugins.installedOutcome")}>
        {t("assistants.plugins.isInstalled", {
          name: outcome.name,
          version: outcome.version,
        })}
      </Alert>
    );
  }
  if (outcome.kind === "approved") {
    return (
      <Alert tone="ok" title={t("assistants.plugins.approvedTitle")}>
        {t("assistants.plugins.isInstalled", {
          name: outcome.approval.name,
          version: outcome.approval.version,
        })}
      </Alert>
    );
  }
  if (outcome.kind === "upgraded") {
    return (
      <Alert tone="ok" title={t("assistants.plugins.upgradedTitle")}>
        {t("assistants.plugins.moved", {
          name: outcome.name,
          from: outcome.from,
          to: outcome.to,
        })}
        {outcome.offered.length > 0 &&
          t("assistants.plugins.offered", { list: outcome.offered.join(", ") })}
      </Alert>
    );
  }
  if (outcome.kind === "checked") {
    return (
      <Alert
        tone={outcome.updates.length ? "warn" : "ok"}
        title={t("assistants.plugins.checkedTitle")}
      >
        <span data-testid="outcome-checked">
          {outcome.updates.length === 0
            ? t("assistants.plugins.upToDate")
            : t("assistants.plugins.available", {
                list: outcome.updates
                  .map((u) => `${u.name} ${u.latest}`)
                  .join(", "),
              })}
        </span>
      </Alert>
    );
  }
  const { result } = outcome;
  const list = (names: string[]) =>
    names.length ? names.join(", ") : t("assistants.plugins.noneList");
  return (
    <Alert
      tone="ok"
      title={t("assistants.plugins.uninstalledTitle", {
        name: result.name,
        version: result.version,
      })}
    >
      <span data-testid="outcome-uninstalled">
        {t("assistants.plugins.removed", {
          agents: list(result.removed.agents),
          skills: list(result.removed.skills),
        })}{" "}
        {result.kept.agents.length + result.kept.skills.length > 0
          ? t("assistants.plugins.kept", {
              agents: list(result.kept.agents),
              skills: list(result.kept.skills),
            })
          : t("assistants.plugins.nothingKept")}
      </span>
    </Alert>
  );
}

/** A gesture button an administrator may press; for anyone else, disabled and explained (ADR 0074). */
function Gesture({
  admin,
  onClick,
  tone,
  busy,
  children,
}: {
  admin: boolean;
  onClick: () => void;
  tone?: "default" | "primary" | "accent" | "danger";
  busy?: boolean;
  children: ReactNode;
}) {
  return (
    <Button
      size="sm"
      tone={tone}
      disabled={!admin || busy}
      aria-describedby={admin ? undefined : "plugins-not-admin"}
      onClick={onClick}
    >
      {children}
    </Button>
  );
}

function InstalledCard({
  org,
  plugin,
  admin,
  profiles,
  onDone,
}: {
  org: string;
  plugin: InstalledPlugin;
  admin: boolean;
  profiles: PluginProfile[] | undefined;
  onDone: (outcome: Outcome) => Promise<void>;
}) {
  const { t } = useMessages();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function upgrade(version: string) {
    setError(null);
    setBusy(true);
    try {
      const answer = await api.upgradePlugin(org, plugin.name, { version });
      if (isPending(answer))
        await onDone({
          kind: "pending",
          name: plugin.name,
          version,
          pending: answer,
        });
      else
        await onDone({
          kind: "upgraded",
          name: plugin.name,
          from: answer.previous_version,
          to: answer.plugin.version,
          offered: answer.offered,
        });
    } catch (cause) {
      setError(why(cause, t));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card
      title={
        <h3 className="text-sm font-semibold">
          <span data-verbatim>{plugin.name}</span> {plugin.version}
        </h3>
      }
      action={
        <span className="flex flex-wrap items-center gap-2">
          {plugin.default && (
            <Badge tone="accent">{t("assistants.plugins.default")}</Badge>
          )}
          {plugin.latest && (
            <Badge tone="warn">
              {t("assistants.plugins.latest", { version: plugin.latest })}
            </Badge>
          )}
        </span>
      }
      data-testid={`installed-${plugin.name}`}
    >
      <div className="space-y-3 text-sm">
        <p className="text-ink-muted" data-verbatim>
          {plugin.description}
        </p>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
          <dt className="text-ink-muted">{t("assistants.plugins.source")}</dt>
          <dd>{plugin.source}</dd>
          <dt className="text-ink-muted">{t("assistants.plugins.digest")}</dt>
          <dd>
            <Code title={plugin.digest}>{shortDigest(plugin.digest)}</Code>
          </dd>
          <dt className="text-ink-muted">
            {t("assistants.plugins.publisher")}
          </dt>
          <dd>
            {plugin.publisher} · {plugin.license}
          </dd>
          <dt className="text-ink-muted">
            {t("assistants.plugins.installed")}
          </dt>
          <dd>
            {t("assistants.plugins.installedBy", {
              date: plugin.installed_at.slice(0, 10),
              by: plugin.installed_by ?? t("assistants.plugins.thePlatform"),
            })}
          </dd>
        </dl>
        <Contents contents={plugin.contents} />
        <ProfileLinks profiles={profilesOf(profiles, plugin.name)} />
        {plugin.contents.servers.length > 0 && (
          <ul
            className="space-y-3"
            aria-label={t("assistants.plugins.serversOf", {
              plugin: plugin.name,
            })}
          >
            {plugin.contents.servers.map((server) => (
              <ServerBlock
                key={server}
                org={org}
                plugin={plugin.name}
                server={server}
                admin={admin}
                implemented={implementedBy(profiles, plugin.name, server)}
              />
            ))}
          </ul>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {plugin.latest && (
            <Gesture
              admin={admin}
              tone="accent"
              busy={busy}
              onClick={() => void upgrade(plugin.latest!)}
            >
              {busy
                ? t("assistants.plugins.upgrading")
                : t("assistants.plugins.upgradeTo", { version: plugin.latest })}
            </Gesture>
          )}
          <Gesture
            admin={admin}
            tone="danger"
            onClick={() => setConfirming(true)}
          >
            {t("assistants.plugins.uninstall")}
          </Gesture>
        </div>
        {confirming && (
          <Confirmation
            question={
              <>
                {t("assistants.plugins.uninstallQuestion", {
                  name: plugin.name,
                  version: plugin.version,
                })}
              </>
            }
            confirmer={t("assistants.plugins.uninstall")}
            action={async () => {
              const result = await api.uninstallPlugin(org, plugin.name);
              await onDone({ kind: "uninstalled", result });
            }}
            onAnnuler={() => setConfirming(false)}
          />
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

/**
 * What an installed plugin brought. Each of its procedures opens, by its id, in the setup panel a
 * connector's form uses (ADR 0215); an id the API does not serve stays plain text.
 */
function Contents({ contents }: { contents: PluginContents }) {
  const { t } = useMessages();
  const kinds = CONTENT_KINDS.filter(({ key }) => contents[key].length > 0);
  if (kinds.length === 0)
    return (
      <p className="text-xs text-ink-muted">
        {t("assistants.plugins.broughtNothing")}
      </p>
    );
  return (
    <ul className="space-y-1" aria-label={t("assistants.plugins.brought")}>
      {kinds.map(({ key }) => {
        const label = contentKindLabel(key);
        const Icon = KIND_ICONS[key];
        return (
          <li
            key={key}
            className="flex items-start gap-2"
            data-testid={`contents-${key}`}
          >
            <Icon
              aria-hidden
              className="mt-0.5 h-4 w-4 shrink-0 text-ink-muted"
            />
            {key === "procedures" ? (
              <span className="flex flex-wrap items-center gap-2">
                <span className="text-ink-muted">{label}:</span>
                {contents.procedures.map((id) => (
                  <ProcedurePanel
                    key={id}
                    procedure={id}
                    label={id}
                    autoOpen={false}
                    fallback={<span data-verbatim>{id}</span>}
                  />
                ))}
              </span>
            ) : (
              <span>
                <span className="text-ink-muted">{label}:</span>{" "}
                <span data-verbatim>{contents[key].join(", ")}</span>
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** How many instances implement a profile, as a person reads it. */
function instanceCount(profile: PluginProfile, t: Translate): string {
  const count = profile.implementations.reduce(
    (n, i) => n + i.instances.length,
    0,
  );
  return t(
    count === 1
      ? "assistants.plugins.instancesOne"
      : "assistants.plugins.instancesMany",
    { count },
  );
}

/** The profiles a plugin declares (ADR 0224), each opening its own page with what implements it. */
function ProfileLinks({ profiles }: { profiles: PluginProfile[] }) {
  const { t } = useMessages();
  if (profiles.length === 0) return null;
  return (
    <ul
      className="space-y-1"
      aria-label={t("assistants.plugins.profilesDeclared")}
      data-testid="profiles-declared"
    >
      {profiles.map((profile) => (
        <li
          key={profile.profile}
          className="flex flex-wrap items-center gap-2"
          data-testid={`profile-${profile.profile}`}
        >
          <ScrollText aria-hidden className="h-4 w-4 text-ink-muted" />
          <span>
            {rich(t("assistants.plugins.profile"), {
              profile: (
                <Link
                  href={profileHref(profile.profile)}
                  className="font-semibold underline"
                  data-verbatim
                >
                  {profile.profile}
                </Link>
              ),
            })}
          </span>
          <span className="text-xs text-ink-muted">
            {t(
              profile.tools.length === 1
                ? "assistants.plugins.toolsOne"
                : "assistants.plugins.toolsMany",
              {
                count: profile.tools.length,
              },
            )}
            , {instanceCount(profile, t)}
          </span>
        </li>
      ))}
    </ul>
  );
}

/**
 * A plugin's server and its instances (ADR 0224 §3): the default one, named after the server, then the named
 * ones, each an organisation connector with its own settings and secrets. An administrator adds an instance
 * by its name and lands on that instance's connector page to configure it; a named instance can be deleted,
 * the default one goes only with its plugin.
 */
function ServerBlock({
  org,
  plugin,
  server,
  admin,
  implemented,
}: {
  org: string;
  plugin: string;
  server: string;
  admin: boolean;
  implemented: string[];
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const instances = useQuery({
    queryKey: ["plugin-instances", org, plugin, server],
    queryFn: () => api.pluginServerInstances(org, plugin, server),
  });
  const [removing, setRemoving] = useState<string | null>(null);
  async function refresh() {
    await Promise.all(
      ["plugin-instances", "plugin-profiles", "org-connectors"].map((key) =>
        client.invalidateQueries({ queryKey: [key, org] }),
      ),
    );
  }
  return (
    <li className="space-y-1" data-testid={`server-${server}`}>
      <div className="flex flex-wrap items-center gap-2">
        <ServerCog aria-hidden className="h-4 w-4 text-ink-muted" />
        <span>
          {rich(t("assistants.plugins.server"), {
            server: <strong data-verbatim>{server}</strong>,
          })}
        </span>
        {implemented.length > 0 && (
          <span
            className="text-xs text-ink-muted"
            data-testid={`implements-${server}`}
          >
            {rich(t("assistants.plugins.implements"), {
              profiles: implemented.map((profile, at) => (
                <span key={profile}>
                  {at > 0 && ", "}
                  <Link
                    href={profileHref(profile)}
                    className="underline"
                    data-verbatim
                  >
                    {profile}
                  </Link>
                </span>
              )),
            })}
          </span>
        )}
      </div>
      <ReadState
        lecture={instances}
        quoi={t("assistants.plugins.instancesReading", { server })}
      />
      <ul
        className="space-y-1 pl-6"
        aria-label={t("assistants.plugins.instancesOf", { server })}
      >
        {(instances.data?.items ?? []).map((instance) => (
          <InstanceLine
            key={instance.name}
            instance={instance}
            admin={admin}
            onRemove={() => setRemoving(instance.name)}
          />
        ))}
      </ul>
      {removing && (
        <Confirmation
          question={
            <>
              {rich(t("assistants.plugins.deleteInstance"), {
                name: <strong data-verbatim>{removing}</strong>,
              })}
            </>
          }
          confirmer={t("assistants.plugins.delete")}
          action={async () => {
            await api.deletePluginServerInstance(org, plugin, server, removing);
            setRemoving(null);
            await refresh();
          }}
          onAnnuler={() => setRemoving(null)}
        />
      )}
      <AddInstance
        org={org}
        plugin={plugin}
        server={server}
        admin={admin}
        taken={(instances.data?.items ?? []).map((i) => i.name)}
        onAdded={refresh}
      />
    </li>
  );
}

function InstanceLine({
  instance,
  admin,
  onRemove,
}: {
  instance: PluginServerInstance;
  admin: boolean;
  onRemove: () => void;
}) {
  const { t } = useMessages();
  const state = instanceState(instance);
  return (
    <li
      className="flex flex-wrap items-center gap-2"
      data-testid={`instance-${instance.name}`}
    >
      <span>
        {rich(t("assistants.plugins.instance"), {
          name: <Code>{instance.name}</Code>,
        })}
      </span>
      {instance.default && (
        <Badge tone="accent">{t("assistants.plugins.default")}</Badge>
      )}
      <Badge tone={state.tone}>{state.label}</Badge>
      {state.label === "unconfigured" && (
        <span className="text-xs text-ink-muted">
          {t("assistants.plugins.noReplica")}
        </span>
      )}
      {instance.state === "failing" && instance.last_error && (
        <span className="text-xs text-danger" data-verbatim>
          {instance.last_error}
        </span>
      )}
      <Link
        href={configureHref(instance.name)}
        className="text-xs underline"
        aria-describedby={admin ? undefined : "plugins-not-admin"}
      >
        {admin
          ? t("assistants.plugins.configure")
          : t("assistants.plugins.viewConnector")}
      </Link>
      {!instance.default && (
        <Gesture admin={admin} tone="danger" onClick={onRemove}>
          {t("assistants.plugins.delete")}
        </Gesture>
      )}
    </li>
  );
}

/** Add an instance: its name first, then the instance's own connector page, where its settings are filled. */
function AddInstance({
  org,
  plugin,
  server,
  admin,
  taken,
  onAdded,
}: {
  org: string;
  plugin: string;
  server: string;
  admin: boolean;
  taken: string[];
  onAdded: () => Promise<void>;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const valid = INSTANCE_NAME.test(name);
  const duplicate = taken.includes(name);
  async function add() {
    setError(null);
    setBusy(true);
    try {
      const created = await api.createPluginServerInstance(
        org,
        plugin,
        server,
        { name },
      );
      await onAdded();
      router.push(configureHref(created.name));
    } catch (cause) {
      setError(why(cause, t));
      setBusy(false);
    }
  }
  if (!open) {
    return (
      <div className="pl-6">
        <Gesture admin={admin} onClick={() => setOpen(true)}>
          {t("assistants.plugins.addInstance")}
        </Gesture>
      </div>
    );
  }
  return (
    <form
      className="space-y-1 pl-6"
      data-testid={`add-instance-${server}`}
      onSubmit={(event) => {
        event.preventDefault();
        if (valid && !duplicate && !busy) void add();
      }}
    >
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("assistants.plugins.newName", { server })}
        </span>
        <Input
          value={name}
          onChange={(event) => setName(event.target.value)}
          aria-describedby={`add-instance-${server}-hint`}
        />
      </label>
      <p id={`add-instance-${server}-hint`} className="text-xs text-ink-muted">
        {instanceNameHint()}{" "}
        {rich(t("assistants.plugins.nameHint"), {
          tool: (
            <Code>{name || t("assistants.plugins.namePlaceholder")}__tool</Code>
          ),
        })}
        {name !== "" && !valid && t("assistants.plugins.invalid")}
        {duplicate && t("assistants.plugins.exists")}
      </p>
      <div className="flex items-center gap-2">
        <Button
          size="sm"
          tone="primary"
          type="submit"
          disabled={!admin || !valid || duplicate || busy}
        >
          {busy
            ? t("assistants.plugins.adding")
            : t("assistants.plugins.addConfigure")}
        </Button>
        <Button
          size="sm"
          type="button"
          onClick={() => {
            setOpen(false);
            setName("");
            setError(null);
          }}
        >
          {t("assistants.plugins.cancel")}
        </Button>
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
    </form>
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

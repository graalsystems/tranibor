// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BadgeCheck,
  BookOpen,
  AppWindow,
  Bot,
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
  NO_RESERVATION,
  reservationBody,
  ReservationFields,
  reservationValid,
  ReservedRemoval,
} from "@/components/connectors/reservation";
import {
  Alert,
  Badge,
  Button,
  Card,
  Code,
  ErrorNote,
  Input,
  ReadState,
} from "@/components/ui";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import { api } from "@/lib/api";
import {
  configureHref,
  CONTENT_KINDS,
  contentsOf,
  type ContentKind,
  contentKindLabel,
  implementedBy,
  INSTANCE_NAME,
  instanceNameHint,
  instanceState,
  isPending,
  pendingReason,
  pluginRefs,
  profileHref,
  profilesOf,
  REQUIRED_MISSING,
  requiredRefusal,
  requiredRefusalText,
  shortDigest,
} from "@/lib/plugins";
import { useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { rich } from "@/components/assistants/rich";
import type {
  InstalledPlugin,
  PluginApproval,
  PluginContents,
  PluginHeldAgent,
  PluginInstallPending,
  PluginProfile,
  PluginRef,
  PluginRequirement,
  PluginServerInstance,
  PluginUninstallResult,
} from "@/lib/types";

/**
 * An installed plugin (S43-08, ADR 0093): what it brought, its profiles, its servers and their instances,
 * its upgrade and its uninstall. It is the "Installed" section of a plugin's own page,
 * `/library/plugins/<name>` (rule A, ADR 0265, OR-1209-plugins). The outcome of a gesture and the
 * administrator's gesture button are shared with the list.
 */

/** What a gesture changes: the lists of plugins, their sources, approvals, profiles, instances and connectors. */
export function usePluginsRefresh(org: string): () => Promise<void> {
  const client = useQueryClient();
  return async () => {
    await Promise.all(
      [
        "plugins",
        "plugin-sources",
        "plugin-approvals",
        "plugin-profiles",
        "plugin-instances",
        "org-connectors",
        "mcp-requests",
      ].map((key) => client.invalidateQueries({ queryKey: [key, org] })),
    );
  };
}

/** The icon of each kind of content: the navigation's own (Agents, Skills, Workflows, MCP servers…). */
const KIND_ICONS: Record<ContentKind, LucideIcon> = {
  agents: Bot,
  skills: BookOpen,
  templates: Workflow,
  evals: BadgeCheck,
  procedures: ScrollText,
  servers: ServerCog,
  apps: AppWindow,
};

/** The agents an upgrade left on their previous version, each with what its conversation suites refused. */
export function HeldAgents({ held }: { held: PluginHeldAgent[] }) {
  const { t } = useMessages();
  if (held.length === 0) return null;
  return (
    <div data-testid="plugins-held">
      <Alert
        tone="warn"
        title={t("assistants.plugins.heldTitle", { count: held.length })}
      >
        <ul className="space-y-1">
          {held.map((h) => (
            <li key={h.agent}>
              {rich(
                t("assistants.plugins.held", {
                  agent: h.agent,
                  version: h.version,
                }),
                { reason: <span data-verbatim>{h.reason}</span> },
              )}
            </li>
          ))}
        </ul>
      </Alert>
    </div>
  );
}

/** What the last gesture answered, said once at the top of the page. */
export type Outcome =
  | {
      kind: "installed";
      name: string;
      version: string;
      alsoInstalled?: PluginRef[];
    }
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
      held: PluginHeldAgent[];
      alsoInstalled?: PluginRef[];
    }
  | { kind: "uninstalled"; result: PluginUninstallResult }
  | { kind: "approved"; approval: PluginApproval }
  | { kind: "checked"; updates: { name: string; latest: string }[] };

/** What the API refused, said to a person: a refusal about required plugins in the console's language
 * (S102-20), any other as the API wrote it. */
export const why = (cause: unknown, t: Translate) =>
  requiredRefusalText(cause) ??
  (cause instanceof Error ? cause.message : t("assistants.plugins.refused"));

/** The plugins the same gesture installed first, as it requires them (S102-20). */
function AlsoInstalled({ refs }: { refs?: PluginRef[] }) {
  const { t } = useMessages();
  if (!refs || refs.length === 0) return null;
  return (
    <span className="block" data-testid="outcome-also-installed">
      {t("assistants.plugins.alsoInstalled", { list: pluginRefs(refs) })}
    </span>
  );
}

/**
 * A gesture refused because its plugin requires plugins the organisation lacks (S102-20): which ones the
 * gesture will also install, at which version, and the button that asks again with `with_required`.
 */
export function RequiredPlugins({
  plugins,
  admin,
  busy,
  label,
  onConfirm,
}: {
  plugins: PluginRequirement[];
  admin: boolean;
  busy: boolean;
  label: string;
  onConfirm: () => void;
}) {
  const { t } = useMessages();
  return (
    <div data-testid="required-plugins">
      <Alert tone="warn" title={t("assistants.plugins.requiredTitle")}>
        <span className="block">
          {t("assistants.plugins.requiredIntro", {
            list: pluginRefs(
              plugins.map((p) => ({ name: p.name, version: p.version ?? p.range })),
            ),
          })}
        </span>
        <span className="mt-2 block">
          <Gesture admin={admin} tone="accent" busy={busy} onClick={onConfirm}>
            {label}
          </Gesture>
        </span>
      </Alert>
    </div>
  );
}

/** The plugins a refusal says the gesture would also install, when the refusal is `required_plugins_missing`. */
export function missingRequired(cause: unknown): PluginRequirement[] | null {
  const refusal = requiredRefusal(cause);
  return refusal?.code === REQUIRED_MISSING ? refusal.plugins : null;
}

export function OutcomeNote({ outcome }: { outcome: Outcome }) {
  const { t } = useMessages();
  if (outcome.kind === "pending") {
    return (
      <Alert tone="warn" title={t("assistants.plugins.pendingTitle")}>
        <span data-testid="outcome-pending">
          {rich(
            t("assistants.plugins.pending", {
              plugin: `${outcome.name}${outcome.version ? ` ${outcome.version}` : ""}`,
            }),
            { reason: <span data-verbatim>{pendingReason(outcome.pending)}</span> },
          )}
        </span>
        <AlsoInstalled refs={outcome.pending.also_installed} />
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
        <AlsoInstalled refs={outcome.alsoInstalled} />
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
      <div className="space-y-2">
        <Alert tone="ok" title={t("assistants.plugins.upgradedTitle")}>
          {t("assistants.plugins.moved", {
            name: outcome.name,
            from: outcome.from,
            to: outcome.to,
          })}
          {outcome.offered.length > 0 &&
            t("assistants.plugins.offered", {
              list: outcome.offered.join(", "),
            })}
          <AlsoInstalled refs={outcome.alsoInstalled} />
        </Alert>
        <HeldAgents held={outcome.held} />
      </div>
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
export function Gesture({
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

export function InstalledCard({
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
  const [required, setRequired] = useState<{
    version: string;
    plugins: PluginRequirement[];
  } | null>(null);
  async function upgrade(version: string, withRequired = false) {
    setError(null);
    setRequired(null);
    setBusy(true);
    try {
      const answer = await api.upgradePlugin(
        org,
        plugin.name,
        withRequired ? { version, with_required: true } : { version },
      );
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
          held: answer.held,
          alsoInstalled: answer.also_installed,
        });
    } catch (cause) {
      const missing = missingRequired(cause);
      if (missing) setRequired({ version, plugins: missing });
      else setError(why(cause, t));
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
        {required && (
          <RequiredPlugins
            plugins={required.plugins}
            admin={admin}
            busy={busy}
            label={t("assistants.plugins.upgradeWithRequired")}
            onConfirm={() => void upgrade(required.version, true)}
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
  const kinds = CONTENT_KINDS.filter(({ key }) => contentsOf(contents, key).length > 0);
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
                <span data-verbatim>{contentsOf(contents, key).join(", ")}</span>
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
              <ReservedRemoval org={org} name={removing} />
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
        <span className="text-xs text-danger-text" data-verbatim>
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
  const [reserved, setReserved] = useState(NO_RESERVATION);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const valid = INSTANCE_NAME.test(name) && reservationValid(reserved);
  const duplicate = taken.includes(name);
  async function add() {
    setError(null);
    setBusy(true);
    try {
      const created = await api.createPluginServerInstance(
        org,
        plugin,
        server,
        { name, ...reservationBody(reserved) },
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
        {name !== "" &&
          !INSTANCE_NAME.test(name) &&
          t("assistants.plugins.invalid")}
        {duplicate && t("assistants.plugins.exists")}
      </p>
      <ReservationFields org={org} value={reserved} onChange={setReserved} />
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
            setReserved(NO_RESERVATION);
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

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { egressFlag, useEgressGuard } from "@/components/egress/egress-provider";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import { SchemaForm, defaultValues, missingFields, withoutFields, type JsonSchema } from "@/components/schema-form";
import { EMPTY_DRAFT, SecretField, bodyOfDrafts, problemOfDraft, type SecretDraft } from "@/components/secret-field";
import { Badge, Button, Card, ErrorNote, Input, ReadState, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { installedConnectorHref } from "@/lib/installed-connectors";
import { connectorTarget } from "@/lib/procedures";
import type { NoticeConnectors, NoticeConnectorTest } from "@/lib/types";

type Setting = NoticeConnectors["offered"][number];
type Provider = NoticeConnectors["providers"][number];

const TONE = { ready: "ok", missing: "danger", incomplete: "warn" } as const;
/** The API's rule for a connector's name (`OrgConnectorCreate.name`). */
const CONNECTOR_NAME = /^[a-z][a-z0-9-]{1,62}$/;

const said = (cause: unknown, fallback: string) =>
  cause instanceof Error && cause.message ? cause.message : fallback;

/**
 * The notice channels an organisation offers its members (ADR 0246 §4, ADR 0294 §2): an ordered list of its
 * connectors, of any type the API says can tell a person. No provider is named here: a plugin's is listed, set up
 * and tried like the platform's own. The administrator tries a channel on themself.
 */
export function NoticeConnectorsAdmin({ org }: { org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const key = ["notice-connectors", org];
  const settings = useQuery({ queryKey: key, queryFn: () => api.noticeConnectors(org), retry: false });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const offered = settings.data?.offered ?? [];
  const names = offered.map((o) => o.connector);

  async function offer(connectors: string[]) {
    client.setQueryData(key, await api.putNoticeConnectors(org, { connectors }));
    await client.invalidateQueries({ queryKey: ["my-notice-channels", org] });
  }
  async function change(connectors: string[]) {
    setBusy(true);
    setError(null);
    try {
      await offer(connectors);
    } catch (cause) {
      setError(said(cause, t("admin.notices.failed")));
    } finally {
      setBusy(false);
    }
  }
  const move = (at: number, by: -1 | 1) => {
    const next = [...names];
    next.splice(at + by, 0, ...next.splice(at, 1));
    void change(next);
  };

  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-ink-muted">{t("admin.notices.intro")}</p>
      {settings.data && offered.length === 0 && (
        <p className="text-sm" data-testid="notices-none">
          {t("admin.notices.noneYet")}
        </p>
      )}
      {offered.map((setting, at) => (
        <OfferedCard
          key={setting.connector}
          org={org}
          setting={setting}
          reaches={settings.data?.providers.find((p) => p.connector_type === setting.connector_type)?.reaches}
          busy={busy}
          onUp={at > 0 ? () => move(at, -1) : null}
          onDown={at < offered.length - 1 ? () => move(at, 1) : null}
          onWithdraw={() => void change(names.filter((n) => n !== setting.connector))}
        />
      ))}
      {error && <ErrorNote>{error}</ErrorNote>}
      {settings.data && (
        <AddCard
          org={org}
          view={settings.data}
          busy={busy}
          onAdd={(name) => void change([...names, name])}
          onCreated={(name) => offer([...names, name])}
        />
      )}
      {settings.data && (
        <Card title={t("admin.notices.webPush")}>
          <p className="text-sm text-ink-muted" data-testid="notices-web-push">
            {t(settings.data.web_push ? "admin.notices.webPushOn" : "admin.notices.webPushOff")}
          </p>
        </Card>
      )}
      <ReadState lecture={settings} quoi={t("admin.notices.read")} />
    </div>
  );
}

function OfferedCard({
  org,
  setting,
  reaches,
  busy,
  onUp,
  onDown,
  onWithdraw,
}: {
  org: string;
  setting: Setting;
  reaches: Provider["reaches"] | undefined;
  busy: boolean;
  onUp: (() => void) | null;
  onDown: (() => void) | null;
  onWithdraw: () => void;
}) {
  const { t } = useMessages();
  const { connector, state } = setting;
  const [trying, setTrying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState<NoticeConnectorTest | null>(null);

  async function tryIt() {
    setTrying(true);
    setError(null);
    setTried(null);
    try {
      setTried(await api.testNoticeConnector(org, connector));
    } catch (cause) {
      setError(said(cause, t("admin.notices.testFailed")));
    } finally {
      setTrying(false);
    }
  }

  async function download(name: string) {
    setError(null);
    try {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await api.noticeConnectorPackage(org, connector));
      link.download = name;
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (cause) {
      setError(said(cause, t("admin.notices.packageFailed")));
    }
  }

  return (
    <Card
      title={setting.label ?? connector}
      action={<Badge tone={TONE[state]}>{t(`admin.notices.state.${state}`)}</Badge>}
    >
      <div className="space-y-3 text-sm" data-testid={`notices-${connector}`}>
        <p className="text-ink-muted">
          <code>{connector}</code>
          {reaches && <> · {t(`admin.notices.reaches.${reaches}`)}</>}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {state === "ready" && (
            <Button disabled={busy || trying} onClick={() => void tryIt()}>
              {t("admin.notices.test")}
            </Button>
          )}
          <Button disabled={busy || !onUp} onClick={() => onUp?.()}>
            {t("shell.noticeChannels.up")}
          </Button>
          <Button disabled={busy || !onDown} onClick={() => onDown?.()}>
            {t("shell.noticeChannels.down")}
          </Button>
          <Button disabled={busy} onClick={onWithdraw}>
            {t("admin.notices.withdraw")}
          </Button>
          {setting.package && (
            <Button disabled={busy} onClick={() => void download(setting.package!)}>
              {t("admin.notices.package")}
            </Button>
          )}
          {state !== "missing" && (
            <Link href={installedConnectorHref(connector)} className="underline">
              {t("admin.notices.settings")}
            </Link>
          )}
        </div>
        {setting.package && (
          <p className="text-ink-muted">{t("admin.notices.packageWhy", { label: setting.label ?? connector })}</p>
        )}
        {tried && (
          <p role="status" data-testid={`notices-${connector}-tried`}>
            {t(`admin.notices.test.${tried.outcome}`, { reason: tried.detail ?? "" })}
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
        {setting.members_can_link === false && (
          <p data-testid={`notices-${connector}-cannot-link`}>
            {t("admin.notices.cannotLink")}{" "}
            <Link href={`/connectors/installed/new?type=${setting.sign_in_type}`} className="underline">
              {t("admin.notices.addSignIn")}
            </Link>
          </p>
        )}
      </div>
    </Card>
  );
}

/** One more channel: a connector the organisation already has, or a new one of any type that can tell a person. */
function AddCard({
  org,
  view,
  busy,
  onAdd,
  onCreated,
}: {
  org: string;
  view: NoticeConnectors;
  busy: boolean;
  onAdd: (connector: string) => void;
  onCreated: (connector: string) => Promise<void>;
}) {
  const { t } = useMessages();
  const [type, setType] = useState("");
  const provider = view.providers.find((p) => p.connector_type === type);
  const taken = [...view.offered, ...view.available].map((s) => s.connector);
  return (
    <Card title={t("admin.notices.add")}>
      <div className="space-y-3 text-sm" data-testid="notices-add">
        {view.available.length > 0 && (
          <ul className="space-y-2">
            {view.available.map((c) => (
              <li key={c.connector} className="flex flex-wrap items-center gap-2">
                <span>
                  {c.label} <code>{c.connector}</code>
                </span>
                {c.state === "ready" ? (
                  <Button size="sm" disabled={busy} onClick={() => onAdd(c.connector)}>
                    {t("admin.notices.offer", { name: c.connector })}
                  </Button>
                ) : (
                  <Link href={installedConnectorHref(c.connector)} className="underline">
                    {t("admin.notices.state.incomplete")}
                  </Link>
                )}
              </li>
            ))}
          </ul>
        )}
        <label className="block space-y-1">
          <span className="block text-xs text-ink-muted">{t("admin.notices.setUp")}</span>
          <Select value={type} onChange={(event) => setType(event.target.value)}>
            <option value="">{t("admin.notices.choose")}</option>
            {view.providers.map((p) => (
              <option key={p.connector_type} value={p.connector_type}>
                {p.label}
              </option>
            ))}
          </Select>
        </label>
        {provider && (
          <NewConnection
            key={provider.connector_type}
            org={org}
            provider={provider}
            taken={taken}
            onDone={async (created) => {
              await onCreated(created);
              setType("");
            }}
          />
        )}
      </div>
    </Card>
  );
}

/** `notices-email`, or the first free `notices-email-2`. */
function freeName(type: string, taken: string[]): string {
  const base = `notices-${type.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`.slice(0, 58);
  let name = base;
  for (let n = 2; taken.includes(name); n += 1) name = `${base}-${n}`;
  return name;
}

/** The settings of a new connector of the provider's type, saved then offered in one gesture. */
function NewConnection({
  org,
  provider,
  taken,
  onDone,
}: {
  org: string;
  provider: Provider;
  taken: string[];
  onDone: (name: string) => Promise<void>;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const guard = useEgressGuard();
  const { needs: needed, elsewhere } = provider;
  const [kind = "", type = ""] = provider.connector_type.split("/");
  const types = useQuery({ queryKey: ["connector-types"], queryFn: () => api.connectorTypes() });
  const declared = types.data?.find((ct) => ct.kind === kind && ct.type === type);
  const [name, setName] = useState(() => freeName(type, taken));
  const [typed, setTyped] = useState<Record<string, unknown> | null>(null);
  const [secrets, setSecrets] = useState<Record<string, SecretDraft>>({});
  // Saved once: if offering it fails, the next press does not declare it a second time.
  const [created, setCreated] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!declared) return <ReadState lecture={types} quoi={t("admin.notices.read")} />;
  const full = (declared.config_schema ?? { type: "object", properties: {} }) as JsonSchema;
  const secretFields = (declared.secret_fields ?? []).filter((field) => !elsewhere.includes(field));
  const schema = withoutFields(full, [...(declared.secret_fields ?? []), ...elsewhere]);
  // Until something is typed, the type's own defaults: the port and STARTTLS are shown as they will be used.
  const config = typed ?? defaultValues(schema);
  const incomplete =
    !CONNECTOR_NAME.test(name) ||
    missingFields(schema, config).length > 0 ||
    Boolean(needed && !secrets[needed]?.text) ||
    Object.values(secrets).some((draft) => problemOfDraft(draft) !== null);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      if (created !== name) {
        await guard(
          (allow) =>
            api.createOrgConnector(org, { name, kind, type, config, ...bodyOfDrafts(secrets), ...egressFlag(allow) }),
          {
            gesture: t("admin.notices.gesture", { name }),
            origin: `org-connector:${name}`,
            reason: `the ${type} connector ${name}`,
          },
        );
        setCreated(name);
        await client.invalidateQueries({ queryKey: ["org-connectors", org] });
      }
      await onDone(name);
    } catch (cause) {
      setError(said(cause, t("admin.notices.failed")));
      setBusy(false);
    }
  }

  return (
    <form
      className="max-w-2xl space-y-3 border-t border-line pt-3"
      data-testid="notices-new"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <ProcedurePanel target={connectorTarget(kind, type)} />
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">{t("admin.notices.name")}</span>
        <Input
          className="w-full"
          value={name}
          aria-invalid={!CONNECTOR_NAME.test(name)}
          onChange={(event) => setName(event.target.value)}
        />
      </label>
      <SchemaForm schema={schema} value={config} onChange={setTyped} />
      {secretFields.map((field) => (
        <SecretField
          key={field}
          field={field}
          draft={secrets[field] ?? EMPTY_DRAFT}
          hint={full.properties?.[field]}
          onChange={(draft) => setSecrets({ ...secrets, [field]: draft })}
        />
      ))}
      {error && <ErrorNote>{error}</ErrorNote>}
      <Button type="submit" tone="accent" disabled={busy || incomplete}>
        {t("admin.notices.save")}
      </Button>
    </form>
  );
}

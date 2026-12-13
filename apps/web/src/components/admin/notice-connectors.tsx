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
import type { NoticeConnectors, NoticeConnectorsPut, NoticeConnectorTest } from "@/lib/types";

type Setting = NoticeConnectors["channels"][number];
type Channel = Setting["channel"];

/** The fields of the connector's type that carry no notice: they are set on the connector's own page. */
const ELSEWHERE: Record<Channel, string[]> = {
  teams: [],
  slack: ["mode", "signing_secret", "app_token"],
  email: ["to"],
};
/** The secret a channel cannot send without; an SMTP relay may need none. */
const NEEDED_SECRET: Partial<Record<Channel, string>> = { teams: "client_secret", slack: "bot_token" };
/** The connector type through which a member proves their account in the chat tool. */
const SIGN_IN_TYPE: Partial<Record<Channel, string>> = {
  teams: "chat_account/entra-oidc",
  slack: "chat_account/slack-oidc",
};
const TONE = { off: "neutral", ready: "ok", missing: "danger", incomplete: "warn" } as const;
/** The API's rule for a connector's name (`OrgConnectorCreate.name`). */
const CONNECTOR_NAME = /^[a-z][a-z0-9-]{1,62}$/;

const said = (cause: unknown, fallback: string) =>
  cause instanceof Error && cause.message ? cause.message : fallback;

/**
 * The notice channels an organisation offers its members (ADR 0246 §4). Each channel is carried by one of the
 * organisation's connectors, chosen here or set up here with its settings and its sealed secret; the members then
 * order what is offered in My account. The administrator tries a channel on themself.
 */
export function NoticeConnectorsAdmin({ org }: { org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const key = ["notice-connectors", org];
  const settings = useQuery({ queryKey: key, queryFn: () => api.noticeConnectors(org), retry: false });
  const channels = settings.data?.channels ?? [];

  async function name(channel: Channel, connector: string | null) {
    const body: NoticeConnectorsPut = Object.fromEntries(
      channels.map((c) => [c.channel, c.channel === channel ? connector : c.connector]),
    );
    client.setQueryData(key, await api.putNoticeConnectors(org, body));
    await client.invalidateQueries({ queryKey: ["my-notice-channels", org] });
  }

  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-ink-muted">{t("admin.notices.intro")}</p>
      {channels.map((setting) => (
        <ChannelCard
          key={setting.channel}
          org={org}
          setting={setting}
          onName={(connector) => name(setting.channel, connector)}
        />
      ))}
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

function ChannelCard({
  org,
  setting,
  onName,
}: {
  org: string;
  setting: Setting;
  onName: (connector: string | null) => Promise<void>;
}) {
  const { t } = useMessages();
  const { channel, connector, state, choices } = setting;
  const title = t(`admin.notices.channel.${channel}`);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState<NoticeConnectorTest | null>(null);

  async function run(gesture: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    setTried(null);
    try {
      await gesture();
    } catch (cause) {
      setError(said(cause, t("admin.notices.failed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={title} action={<Badge tone={TONE[state]}>{t(`admin.notices.state.${state}`)}</Badge>}>
      <div className="space-y-3 text-sm" data-testid={`notices-${channel}`}>
        <p className="text-ink-muted">{t(`admin.notices.about.${channel}`)}</p>
        <div className="flex flex-wrap items-end gap-2">
          <label className="space-y-1">
            <span className="block text-xs text-ink-muted">{t("admin.notices.carriedBy")}</span>
            <Select
              value={connector ?? ""}
              disabled={busy}
              aria-label={`${title}: ${t("admin.notices.carriedBy")}`}
              onChange={(event) => void run(() => onName(event.target.value || null))}
            >
              <option value="">{t("admin.notices.none")}</option>
              {connector && !choices.includes(connector) && (
                <option value={connector}>{t("admin.notices.gone", { name: connector })}</option>
              )}
              {choices.map((choice) => (
                <option key={choice} value={choice}>
                  {choice}
                </option>
              ))}
            </Select>
          </label>
          {state === "ready" && (
            <Button
              disabled={busy}
              onClick={() => void run(async () => setTried(await api.testNoticeConnector(org, channel)))}
            >
              {t("admin.notices.test")}
            </Button>
          )}
          <Button disabled={busy} onClick={() => setAdding(!adding)}>
            {t(adding ? "admin.notices.cancel" : "admin.notices.setUp")}
          </Button>
          {connector && choices.includes(connector) && (
            <Link href={installedConnectorHref(connector)} className="pb-1.5 underline">
              {t("admin.notices.settings")}
            </Link>
          )}
        </div>
        {tried && (
          <p role="status" data-testid={`notices-${channel}-tried`}>
            {t(`admin.notices.test.${tried.outcome}`, { reason: tried.detail ?? "" })}
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
        {connector && setting.members_can_link === false && (
          <p data-testid={`notices-${channel}-cannot-link`}>
            {t("admin.notices.cannotLink")}{" "}
            <Link href={`/connectors/installed/new?type=${SIGN_IN_TYPE[channel]}`} className="underline">
              {t("admin.notices.addSignIn")}
            </Link>
          </p>
        )}
        {adding && (
          <NewConnection
            org={org}
            setting={setting}
            onDone={async (created) => {
              await onName(created);
              setAdding(false);
            }}
          />
        )}
      </div>
    </Card>
  );
}

/** The settings of a new connector of the channel's type, saved then named for the channel in one gesture. */
function NewConnection({
  org,
  setting,
  onDone,
}: {
  org: string;
  setting: Setting;
  onDone: (name: string) => Promise<void>;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const guard = useEgressGuard();
  const { channel, choices } = setting;
  const [kind = "", type = ""] = setting.connector_type.split("/");
  const types = useQuery({ queryKey: ["connector-types"], queryFn: () => api.connectorTypes() });
  const declared = types.data?.find((ct) => ct.kind === kind && ct.type === type);
  const [name, setName] = useState(
    choices.includes(`notices-${channel}`) ? `notices-${channel}-${choices.length + 1}` : `notices-${channel}`,
  );
  const [typed, setTyped] = useState<Record<string, unknown> | null>(null);
  const [secrets, setSecrets] = useState<Record<string, SecretDraft>>({});
  // Saved once: if naming it for the channel fails, the next press does not declare it a second time.
  const [created, setCreated] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!declared) return <ReadState lecture={types} quoi={t("admin.notices.read")} />;
  const full = (declared.config_schema ?? { type: "object", properties: {} }) as JsonSchema;
  const secretFields = (declared.secret_fields ?? []).filter((field) => !ELSEWHERE[channel].includes(field));
  const schema = withoutFields(full, [...(declared.secret_fields ?? []), ...ELSEWHERE[channel]]);
  // Until something is typed, the type's own defaults: the port and STARTTLS are shown as they will be used.
  const config = typed ?? defaultValues(schema);
  const needed = NEEDED_SECRET[channel];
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
      data-testid={`notices-${channel}-form`}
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

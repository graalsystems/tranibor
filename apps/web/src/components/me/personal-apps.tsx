// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import type {
  AppPersonal,
  AppPersonalNeed,
  AppPersonalOffer,
  AppPhoneLink,
} from "@tranibor/contracts/api";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { defaultValues, missingFields, SchemaForm, type JsonSchema } from "@/components/schema-form";
import { Button, Card, ErrorNote, Select } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { orgAppApi } from "@/lib/apps/api";
import { countdown, secondsLeft } from "@/lib/device-pairing";
import { LANGUAGE_NAMES, useMessages } from "@/lib/i18n";
import { encodeQr, qrPath, QUIET_ZONE } from "@/lib/qr";

const refused = (cause: unknown) => (cause instanceof ApiError || cause instanceof Error ? cause.message : String(cause));

/** A project's address is made for the person: they name nothing. */
const newSlug = (app: string) => `${app.slice(0, 40)}-${crypto.randomUUID().slice(0, 8)}`;

export function PersonalApps({ org }: { org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const apps = useQuery({ queryKey: ["personal-apps", org], queryFn: () => orgAppApi.personalApps(org) });
  const reread = () => void client.invalidateQueries({ queryKey: ["personal-apps", org] });

  if (apps.isError) return <ErrorNote>{refused(apps.error)}</ErrorNote>;
  if (!apps.data) return <p className="text-sm text-ink-muted">{t("myApps.loading")}</p>;
  const { enabled, items, offers } = apps.data;
  const offered = offers.filter((offer) => !items.some((item) => item.plugin === offer.plugin && item.app === offer.app));
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-muted">{t("myApps.intro")}</p>
      {!enabled && <p role="status" className="text-sm">{t("myApps.off")}</p>}
      {items.map((item) => (
        <Mine key={item.slug} org={org} item={item} enabled={enabled} onChanged={reread} />
      ))}
      {offered.map((offer) => (
        <Offer key={`${offer.plugin}/${offer.app}`} org={org} offer={offer} onChanged={reread} />
      ))}
      {items.length === 0 && offered.length === 0 && enabled && <p className="text-sm">{t("myApps.none")}</p>}
    </div>
  );
}

/** What an app will read and do, in plain words, one connector at a time. */
function NeedList({ needs }: { needs: AppPersonalNeed[] }) {
  const { t } = useMessages();
  return (
    <ul className="space-y-2" data-testid="needs">
      {needs.map((need) => (
        <li key={need.connector} className="rounded-md border border-line p-2 [overflow-wrap:anywhere]">
          <p className="font-medium" data-verbatim>{need.connector}</p>
          <p>{t(need.as === "person" ? "myApps.asYou" : "myApps.asOrganisation")}</p>
          {need.why && <p className="text-ink-muted" data-verbatim>{need.why}</p>}
          {need.reads.length > 0 && <p>{t("myApps.reads", { names: need.reads.join(", ") })}</p>}
          {need.operations.length > 0 && <p>{t("myApps.does", { names: need.operations.join(", ") })}</p>}
          {Object.entries(need.unshown).map(([operation, names]) => (
            <p key={operation}>{t("myApps.unshown", { operation, names: names.join(", ") })}</p>
          ))}
        </li>
      ))}
    </ul>
  );
}

function Offer({ org, offer, onChanged }: { org: string; offer: AppPersonalOffer; onChanged: () => void }) {
  const { t, locale } = useMessages();
  const schema = offer.settings as JsonSchema;
  const [settings, setSettings] = useState<Record<string, unknown>>(() => defaultValues(schema));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // One key per request's content: a retry is the same app.
  const sent = useRef({ settings: "", key: "", slug: "" });

  async function install() {
    const written = JSON.stringify(settings);
    if (sent.current.key === "" || sent.current.settings !== written)
      sent.current = { settings: written, key: crypto.randomUUID(), slug: newSlug(offer.app) };
    setBusy(true);
    setError(null);
    try {
      await orgAppApi.installPersonal(
        org,
        {
          plugin: offer.plugin,
          app: offer.app,
          slug: sent.current.slug,
          language: locale === "fr" ? "fr" : "en",
          time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
          settings,
        },
        sent.current.key,
      );
      onChanged();
    } catch (cause) {
      setError(refused(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={offer.display} data-testid={`offer-${offer.app}`}>
      <div className="space-y-3 text-sm">
        {offer.description && <p data-verbatim>{offer.description}</p>}
        <h3 className="font-medium">{t("myApps.willDo")}</h3>
        <NeedList needs={offer.needs} />
        {Object.keys(schema.properties ?? {}).length > 0 && (
          <SchemaForm schema={schema} value={settings} onChange={setSettings} org={org} />
        )}
        <Button tone="primary" disabled={busy || missingFields(schema, settings).length > 0} onClick={() => void install()}>
          {t("myApps.install")}
        </Button>
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

function Mine({ org, item, enabled, onChanged }: { org: string; item: AppPersonal; enabled: boolean; onChanged: () => void }) {
  const { t } = useMessages();
  const [error, setError] = useState<string | null>(null);

  async function run(gesture: () => Promise<unknown>) {
    setError(null);
    try {
      await gesture();
      onChanged();
    } catch (cause) {
      setError(refused(cause));
    }
  }

  const accounts = item.agreed.filter((need) => need.as === "person");
  return (
    <Card title={item.display} data-testid={`mine-${item.slug}`}>
      <div className="space-y-3 text-sm">
        <p>
          {t(`myApps.status.${item.status}`)} · {t("myApps.version", { version: item.version })}
        </p>
        <p className="flex flex-wrap gap-3">
          <a className="underline" href={item.address} target="_blank" rel="noreferrer">
            {t("myApps.open")}
          </a>
          {accounts.map((need) => (
            <Link
              key={need.connector}
              className="underline"
              href={`/me/connected-accounts/${encodeURIComponent(need.connector)}/connect?org=${encodeURIComponent(org)}`}
            >
              {t("myApps.connect", { name: need.connector })}
            </Link>
          ))}
        </p>
        {item.missing.length > 0 && (
          <ul role="status" className="list-inside list-disc">
            {item.missing.map((missing, index) => (
              <li key={index}>
                {t(`appsAdmin.missing.${missing.code}`, { name: missing.name ?? "", operation: missing.operation ?? "" })}
              </li>
            ))}
          </ul>
        )}

        {item.update && (
          <div className="space-y-2 rounded-md border border-line p-3" data-testid="update">
            <p className="font-medium">{t("myApps.update.title", { version: item.update.version })}</p>
            {item.update.adds.length > 0 ? (
              <>
                <p>{t("myApps.update.adds")}</p>
                <ul className="list-inside list-disc" data-verbatim>
                  {item.update.adds.map((added) => (
                    <li key={added}>{added}</li>
                  ))}
                </ul>
              </>
            ) : (
              <p>{t("myApps.update.nothingMore")}</p>
            )}
            <NeedList needs={item.update.needs} />
            {enabled && (
              <Button
                tone="primary"
                onClick={() => void run(() => orgAppApi.updatePersonalVersion(org, item.slug, { digest: item.update!.digest }))}
              >
                {t("myApps.update.accept")}
              </Button>
            )}
          </div>
        )}

        <details>
          <summary>{t("myApps.mayDo")}</summary>
          <NeedList needs={item.agreed} />
        </details>
        <Settings org={org} item={item} onChanged={onChanged} />
        {enabled && item.status !== "suspended" && <Phone org={org} slug={item.slug} />}
        <Export org={org} item={item} run={run} />

        <ConfirmedGesture
          tonDuBouton="danger"
          question={t("myApps.removeAsk")}
          confirmer={t("myApps.remove")}
          action={() => orgAppApi.removePersonal(org, item.slug)}
          onDone={onChanged}
        >
          {t("myApps.remove")}
        </ConfirmedGesture>
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

function Settings({ org, item, onChanged }: { org: string; item: AppPersonal; onChanged: () => void }) {
  const { t } = useMessages();
  const schema = item.settings_schema as JsonSchema;
  const [settings, setSettings] = useState<Record<string, unknown>>(item.settings as Record<string, unknown>);
  const [timeZone, setTimeZone] = useState(item.time_zone);
  const [language, setLanguage] = useState<"en" | "fr">(item.language === "fr" ? "fr" : "en");
  const [said, setSaid] = useState<{ error?: string } | null>(null);

  async function save() {
    setSaid(null);
    try {
      await orgAppApi.updatePersonal(org, item.slug, { settings, time_zone: timeZone, language });
      setSaid({});
      onChanged();
    } catch (cause) {
      setSaid({ error: refused(cause) });
    }
  }

  return (
    <details>
      <summary>{t("myApps.settings")}</summary>
      <form
        className="space-y-3 pt-2"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">{t("appsAdmin.add.language")}</span>
          <Select value={language} onChange={(event) => setLanguage(event.target.value === "fr" ? "fr" : "en")}>
            <option value="en">{LANGUAGE_NAMES.en}</option>
            <option value="fr">{LANGUAGE_NAMES.fr}</option>
          </Select>
        </label>
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">{t("appsAdmin.add.timeZone")}</span>
          <Select value={timeZone} onChange={(event) => setTimeZone(event.target.value)}>
            {[...new Set([timeZone, ...Intl.supportedValuesOf("timeZone")])].map((zone) => (
              <option key={zone} value={zone}>
                {zone}
              </option>
            ))}
          </Select>
        </label>
        {Object.keys(schema.properties ?? {}).length > 0 && (
          <SchemaForm schema={schema} value={settings} onChange={setSettings} org={org} />
        )}
        <Button type="submit" size="sm" disabled={missingFields(schema, settings).length > 0}>
          {t("appsAdmin.save")}
        </Button>
        {said && !said.error && <p role="status">{t("appsAdmin.saved")}</p>}
        {said?.error && <ErrorNote>{said.error}</ErrorNote>}
      </form>
    </details>
  );
}

/** The link to the person's own phone: asked for, shown once, gone when its time is up. */
function Phone({ org, slug }: { org: string; slug: string }) {
  const { t } = useMessages();
  const [link, setLink] = useState<AppPhoneLink | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!link) return;
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(tick);
  }, [link]);
  const left = link ? secondsLeft(link.expires_at, now) : 0;

  async function make() {
    setError(null);
    try {
      const made = await orgAppApi.linkPersonalPhone(org, slug);
      setNow(Date.now());
      setLink(made);
    } catch (cause) {
      setError(refused(cause));
    }
  }

  return (
    <div className="space-y-2">
      <Button size="sm" onClick={() => void make()}>
        {t("myApps.phone.ask")}
      </Button>
      {link && left > 0 && (
        <div className="space-y-2" data-testid="phone-link">
          <p role="status">{t("myApps.phone.valid", { left: countdown(left) })}</p>
          <Qr text={link.link} label={t("myApps.phone.qr")} />
          <code className="block select-all break-all rounded bg-surface p-2">{link.link}</code>
        </div>
      )}
      {link && left === 0 && <p role="status">{t("myApps.phone.expired")}</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

function Qr({ text, label }: { text: string; label: string }) {
  const modules = useMemo(() => encodeQr(text), [text]);
  const side = modules.length + QUIET_ZONE * 2;
  return (
    <svg
      role="img"
      aria-label={label}
      viewBox={`0 0 ${side} ${side}`}
      shapeRendering="crispEdges"
      className="size-56 max-w-full rounded bg-white text-black"
    >
      <path d={qrPath(modules)} fill="currentColor" />
    </svg>
  );
}

function Export({ org, item, run }: { org: string; item: AppPersonal; run: (gesture: () => Promise<unknown>) => Promise<void> }) {
  const { t } = useMessages();
  const asked = item.latest_export;
  // The export being prepared is read again until it is not.
  const followed = useQuery({
    queryKey: ["personal-export", org, item.slug, asked?.id],
    queryFn: () => orgAppApi.personalExport(org, item.slug, asked!.id),
    enabled: asked?.status === "preparing",
    refetchInterval: 3000,
  });
  const status = followed.data?.status ?? asked?.status;

  async function download(id: string) {
    const url = URL.createObjectURL(await orgAppApi.personalExportFile(org, item.slug, id));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${item.slug}-export.zip`;
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" disabled={status === "preparing"} onClick={() => void run(() => orgAppApi.exportPersonal(org, item.slug))}>
        {t("myApps.export.ask")}
      </Button>
      {status && <span role="status">{t(`myApps.export.${status}`)}</span>}
      {asked && status === "ready" && (
        <Button size="sm" onClick={() => void run(() => download(asked.id))}>
          {t("myApps.export.download")}
        </Button>
      )}
    </div>
  );
}

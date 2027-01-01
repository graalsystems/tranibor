// SPDX-License-Identifier: Apache-2.0
"use client";

/** A customer's name, reference, language, time zone, the app's settings and its look: loaded when asked for. */
import { useState } from "react";
import type { AppInstallation, AppInstallationUpdate } from "@tranibor/contracts/api";
import { missingFields, SchemaForm, type JsonSchema } from "@/components/schema-form";
import { Button, ErrorNote, Input, Select } from "@/components/ui";
import { orgAppApi } from "@/lib/apps/api";
import { LANGUAGE_NAMES, useMessages } from "@/lib/i18n";
import { said } from "./common";
import { LookFields, type Look } from "./look";

export function EditCustomer({
  org,
  installation,
  schema,
  onSaved,
}: {
  org: string;
  installation: AppInstallation;
  schema: JsonSchema;
  onSaved: () => void;
}) {
  const { t } = useMessages();
  const [customer, setCustomer] = useState(installation.customer);
  const [reference, setReference] = useState(installation.reference ?? "");
  const [language, setLanguage] = useState(installation.language === "fr" ? ("fr" as const) : ("en" as const));
  const [timeZone, setTimeZone] = useState(installation.time_zone);
  const [settings, setSettings] = useState<Record<string, unknown>>(installation.settings as Record<string, unknown>);
  const [look, setLook] = useState<Look>(installation.look ?? {});
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function save() {
    setError(null);
    setSaved(false);
    const body: AppInstallationUpdate = {
      customer: customer.trim(),
      reference: reference.trim() || null,
      language,
      time_zone: timeZone,
      settings,
      look,
    };
    try {
      await orgAppApi.updateInstallation(org, installation.slug, body);
      setSaved(true);
      onSaved();
    } catch (cause) {
      setError(said(cause, t("appsAdmin.refused")));
    }
  }

  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <div className="grid gap-3 md:grid-cols-2">
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">{t("appsAdmin.add.name")}</span>
          <Input required maxLength={120} value={customer} onChange={(event) => setCustomer(event.target.value)} />
        </label>
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">{t("appsAdmin.add.reference")}</span>
          <Input maxLength={120} value={reference} onChange={(event) => setReference(event.target.value)} />
        </label>
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">{t("appsAdmin.add.language")}</span>
          <Select value={language} onChange={(event) => setLanguage(event.target.value === "fr" ? "fr" : "en")}>
            <option value="en">{LANGUAGE_NAMES.en}</option>
            <option value="fr">{LANGUAGE_NAMES.fr}</option>
          </Select>
        </label>
        <label className="space-y-1">
          <span className="text-xs text-ink-muted">{t("appsAdmin.add.timeZone")}</span>
          <Select value={timeZone} onChange={(event) => setTimeZone(event.target.value)}>
            {[...new Set([timeZone, ...Intl.supportedValuesOf("timeZone")])].map((zone) => (
              <option key={zone} value={zone}>
                {zone}
              </option>
            ))}
          </Select>
        </label>
      </div>
      <SchemaForm schema={schema} value={settings} onChange={setSettings} org={org} />
      <LookFields customer={customer} value={look} onChange={setLook} />
      <Button
        type="submit"
        size="sm"
        tone="primary"
        disabled={!customer.trim() || missingFields(schema, settings).length > 0}
      >
        {t("appsAdmin.save")}
      </Button>
      {saved && <p className="text-xs text-ink-muted">{t("appsAdmin.saved")}</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
    </form>
  );
}

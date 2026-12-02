// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, Input, Select } from "@/components/ui";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { richMessage } from "./rich-message";

const SLUG = /^[a-z0-9][a-z0-9-]*$/;
/** The currencies the ledger holds itself: they need no declared rate (ADR 0214). */
const LEDGER = ["EUR", "USD"];

/** Every currency this browser knows, the ledger's two first; the API is the judge of a code (ISO 4217). */
function currencyCodes(selected: string): string[] {
  const known =
    typeof Intl.supportedValuesOf === "function"
      ? Intl.supportedValuesOf("currency")
      : [];
  return [...new Set([...LEDGER, selected, ...known])];
}

/**
 * The organisation itself (S40-24): its display name and cost currency, which its administrator
 * changes, and its slug, which only a platform administrator changes — behind a confirmation that
 * lists what the change breaks. Global memories follow the slug (they live under a key pinned at the
 * first change), so they are not on that list.
 */
export function OrganisationCard({
  org,
  canEdit,
}: {
  org: string;
  canEdit: boolean;
}) {
  const { orgs, selectOrg } = useSession();
  const client = useQueryClient();
  const { t } = useMessages();
  const current = (orgs ?? []).find((o) => o.slug === org);
  // The same read the sign-in card does: only a platform administrator is answered (403 otherwise).
  const platform = useQuery({
    queryKey: ["platform-identity"],
    queryFn: () => api.platformIdentity(),
    retry: false,
  });
  const [name, setName] = useState<string | null>(null);
  const [currency, setCurrency] = useState<string | null>(null);
  const [rate, setRate] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const shownName = name ?? current?.name ?? "";
  const shownCurrency = currency ?? current?.currency ?? "EUR";
  // Spend is measured in USD: any other currency is shown at the rate the organisation declares (ADR 0214).
  const declares = !LEDGER.includes(shownCurrency);
  const shownRate =
    rate ??
    (current?.currency === shownCurrency && current?.fx_rate
      ? String(current.fx_rate)
      : "");
  const rateValue = Number(shownRate);
  const rateValid =
    !declares ||
    (shownRate.trim() !== "" && Number.isFinite(rateValue) && rateValue > 0);

  async function save() {
    setError(null);
    setSaved(false);
    try {
      await api.updateOrg(org, {
        name: shownName.trim(),
        currency: shownCurrency,
        ...(declares ? { fx_rate: rateValue } : {}),
      });
      await client.invalidateQueries({ queryKey: ["orgs"] });
      setName(null);
      setCurrency(null);
      setRate(null);
      setSaved(true);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    }
  }

  async function changeSlug(typed: string) {
    if (!SLUG.test(typed)) throw new Error(t("admin.organisation.slugInvalid"));
    if (typed === org) throw new Error(t("admin.organisation.slugSame"));
    await api.updateOrg(org, { slug: typed });
    // The console follows the organisation: remember the new slug, then reload on /admin so nothing
    // keyed by the old one survives.
    selectOrg(typed);
    window.location.assign(
      new URL("/admin", window.location.origin).toString(),
    );
  }

  const valid =
    shownName.trim().length >= 1 && shownName.trim().length <= 200 && rateValid;
  return (
    <Card title={t("admin.organisation.title")} className="lg:col-span-2">
      <form
        className="flex flex-wrap items-end gap-3 text-sm"
        onSubmit={(event) => {
          event.preventDefault();
          if (canEdit && valid) void save();
        }}
      >
        <label className="flex min-w-0 flex-1 flex-col gap-1">
          <span className="text-xs text-ink-muted">
            {t("admin.organisation.displayName")}
          </span>
          <Input
            value={shownName}
            maxLength={200}
            disabled={!canEdit}
            onChange={(event) => setName(event.target.value)}
            className="min-w-0"
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-ink-muted">
            {t("admin.organisation.currency")}
          </span>
          <Select
            value={shownCurrency}
            disabled={!canEdit}
            onChange={(event) => setCurrency(event.target.value)}
          >
            {currencyCodes(shownCurrency).map((code) => (
              <option key={code} value={code}>
                {code}
              </option>
            ))}
          </Select>
        </label>
        {declares && (
          <label className="flex flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("admin.organisation.rate", { currency: shownCurrency })}
            </span>
            <Input
              inputMode="decimal"
              value={shownRate}
              disabled={!canEdit}
              onChange={(event) => setRate(event.target.value)}
              className="w-40"
            />
          </label>
        )}
        {canEdit && (
          <Button size="sm" tone="primary" type="submit" disabled={!valid}>
            {t("admin.organisation.save")}
          </Button>
        )}
      </form>
      {declares && (
        <p className="mt-2 text-xs text-ink-muted" data-testid="rate-note">
          {current?.currency === shownCurrency && current?.fx_rate_set_on
            ? t("admin.organisation.rateNoteSet", {
                currency: shownCurrency,
                date: current.fx_rate_set_on,
              })
            : t("admin.organisation.rateNote", { currency: shownCurrency })}
        </p>
      )}
      {saved && (
        <p className="mt-2 text-xs text-ink-muted">
          {t("admin.organisation.saved")}
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <p className="mt-3 text-xs text-ink-muted">
        {richMessage(t("admin.organisation.slugLine"), {
          slug: (
            <code className="font-mono" data-verbatim>
              {org}
            </code>
          ),
        })}
      </p>
      {platform.isSuccess && (
        <div className="mt-2">
          <ConfirmedGesture
            ton="primary"
            question={
              <>
                {richMessage(t("admin.organisation.slugQuestion"), {
                  slug: <code className="font-mono">{org}</code>,
                  mcp: (
                    <code className="font-mono">
                      /mcp/projects/{org}:&lt;project&gt;
                    </code>
                  ),
                  a2a: <code className="font-mono">/a2a/orgs/{org}</code>,
                  idp: (
                    <code className="font-mono">
                      tranibor:{org}:&lt;group&gt;
                    </code>
                  ),
                  cli: <code className="font-mono">--org {org}</code>,
                })}
              </>
            }
            confirmer={t("admin.organisation.changeSlug")}
            reason={{ label: t("admin.organisation.newSlug"), required: true }}
            action={changeSlug}
          >
            {t("admin.organisation.changeSlug")}
          </ConfirmedGesture>
        </div>
      )}
    </Card>
  );
}

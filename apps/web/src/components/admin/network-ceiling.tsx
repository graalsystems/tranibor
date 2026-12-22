// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  Button,
  Disclosure,
  ErrorNote,
  Field,
  Input,
  Select,
  Textarea,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { type CeilingNetwork, parseHosts } from "@/lib/network";
import { richMessage } from "./rich-message";

type AllowMode = "nocap" | "any" | "listed";

function modeOf(network: CeilingNetwork): AllowMode {
  if (network.allow_domains == null) return "nocap";
  return network.allow_domains.length === 1 && network.allow_domains[0] === "*"
    ? "any"
    : "listed";
}

const toText = (hosts: string[] | null | undefined) => (hosts ?? []).join("\n");
const toNumber = (text: string): number | null => {
  const n = Number.parseInt(text, 10);
  return Number.isFinite(n) && n >= 1 ? n : null;
};

/** What is set, in one line: the widest set of hosts, then what else bounds a run. */
function summaryOf(
  network: CeilingNetwork,
  t: (key: MessageKey, values?: Record<string, string | number>) => string,
): string {
  const mode = modeOf(network);
  const allowed = network.allow_domains?.length ?? 0;
  const denied = network.deny_domains?.length ?? 0;
  const parts = [
    mode === "nocap"
      ? t("admin.networkCeiling.noCap")
      : mode === "any"
        ? t("admin.networkCeiling.any")
        : t("admin.networkCeiling.summaryAllowed", { count: allowed }),
  ];
  if (denied > 0)
    parts.push(t("admin.networkCeiling.summaryDenied", { count: denied }));
  if (network.per_host_per_minute)
    parts.push(
      t("admin.networkCeiling.summaryPerHost", {
        count: network.per_host_per_minute,
      }),
    );
  if (network.per_run_per_minute)
    parts.push(
      t("admin.networkCeiling.summaryPerRun", {
        count: network.per_run_per_minute,
      }),
    );
  if (network.builtin_web_tools)
    parts.push(
      t(
        network.builtin_web_tools === "deny"
          ? "admin.networkCeiling.summaryToolsDenied"
          : "admin.networkCeiling.summaryToolsAllowed",
      ),
    );
  return parts.join(" · ");
}

/**
 * The organisation's network access (ADR 0070): the widest set of hosts a project or an agent may
 * allow, the hosts no run may reach, how often one host may be called, and who to contact. It is the
 * `network` section of the policy ceiling: saving reads the whole ceiling again and replaces only that
 * section, so this card and the JSON card never erase each other.
 */
export function NetworkCeilingCard({
  org,
  canEdit,
}: {
  org: string;
  canEdit: boolean;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const ceiling = useQuery({
    queryKey: ["policy-ceiling", org],
    queryFn: () => api.policyCeiling(org),
  });
  const stored =
    ((ceiling.data?.ceiling ?? {}) as { network?: CeilingNetwork }).network ??
    {};
  const [mode, setMode] = useState<AllowMode | null>(null);
  const [allow, setAllow] = useState<string | null>(null);
  const [deny, setDeny] = useState<string | null>(null);
  const [perHost, setPerHost] = useState<string | null>(null);
  const [perRun, setPerRun] = useState<string | null>(null);
  const [webTools, setWebTools] = useState<string | null>(null);
  const [contact, setContact] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const shownMode = mode ?? modeOf(stored);
  const shownAllow =
    allow ?? (shownMode === "listed" ? toText(stored.allow_domains) : "");
  const shownDeny = deny ?? toText(stored.deny_domains);
  const shownPerHost = perHost ?? String(stored.per_host_per_minute ?? "");
  const shownPerRun = perRun ?? String(stored.per_run_per_minute ?? "");
  const shownTools = webTools ?? stored.builtin_web_tools ?? "";
  const shownContact = contact ?? stored.user_agent_contact ?? "";

  async function save() {
    setError(null);
    setSaved(false);
    const allowed =
      shownMode === "listed"
        ? parseHosts(shownAllow)
        : { hosts: [], problems: [] };
    const denied = parseHosts(shownDeny);
    const problems = [...allowed.problems, ...denied.problems];
    if (problems.length) return setError(problems.join(" "));
    if (shownMode === "listed" && allowed.hosts.length === 0)
      return setError(t("admin.networkCeiling.nameOne"));
    const network: CeilingNetwork = {
      allow_domains:
        shownMode === "nocap"
          ? null
          : shownMode === "any"
            ? ["*"]
            : allowed.hosts,
      deny_domains: denied.hosts,
      per_host_per_minute: toNumber(shownPerHost),
      per_run_per_minute: toNumber(shownPerRun),
      builtin_web_tools:
        shownTools === "allow" || shownTools === "deny" ? shownTools : null,
      user_agent_contact: shownContact.trim() || null,
    };
    try {
      // Read the ceiling again: the JSON card, or another administrator, may have changed the rest.
      const fresh = await api.policyCeiling(org);
      await api.putPolicyCeiling(org, { ...(fresh.ceiling ?? {}), network });
      setMode(null);
      setAllow(null);
      setDeny(null);
      setPerHost(null);
      setPerRun(null);
      setWebTools(null);
      setContact(null);
      setSaved(true);
      await client.invalidateQueries({ queryKey: ["policy-ceiling", org] });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    }
  }

  const readOnly = !canEdit;
  return (
    <Disclosure
      title={<h2 className="inline">{t("admin.networkCeiling.title")}</h2>}
      summary={ceiling.data ? summaryOf(stored, t) : undefined}
    >
      <div className="space-y-3 text-sm">
        <p className="text-ink-muted">
          {richMessage(t("admin.networkCeiling.intro", { org }), {
            wildcard: <code>*.example.com</code>,
          })}
        </p>
        <fieldset className="space-y-1.5" disabled={readOnly}>
          <legend className="text-xs font-medium text-ink-muted">
            {t("admin.networkCeiling.allowed")}
          </legend>
          {(
            [
              [
                "nocap",
                "admin.networkCeiling.noCap",
                "admin.networkCeiling.noCapHint",
              ],
              [
                "any",
                "admin.networkCeiling.any",
                "admin.networkCeiling.anyHint",
              ],
              [
                "listed",
                "admin.networkCeiling.listed",
                "admin.networkCeiling.listedHint",
              ],
            ] as const
          ).map(([value, label, hint]) => (
            <label key={value} className="flex items-start gap-2">
              <input
                type="radio"
                name="network-allow"
                className="mt-1"
                checked={shownMode === value}
                onChange={() => setMode(value)}
              />
              <span>
                {t(label)}{" "}
                <span className="text-xs text-ink-muted">— {t(hint)}</span>
              </span>
            </label>
          ))}
        </fieldset>
        {shownMode === "listed" && (
          <Field
            label={t("admin.networkCeiling.allowed")}
            hint={t("admin.networkCeiling.onePerLine")}
          >
            {(props) => (
              <Textarea
                {...props}
                rows={4}
                value={shownAllow}
                readOnly={readOnly}
                onChange={(e) => setAllow(e.target.value)}
              />
            )}
          </Field>
        )}
        <Field
          label={t("admin.networkCeiling.denied")}
          hint={t("admin.networkCeiling.deniedHint")}
        >
          {(props) => (
            <Textarea
              {...props}
              rows={3}
              value={shownDeny}
              readOnly={readOnly}
              onChange={(e) => setDeny(e.target.value)}
            />
          )}
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label={t("admin.networkCeiling.perHost")}
            hint={t("admin.networkCeiling.perHostHint")}
          >
            {(props) => (
              <Input
                {...props}
                inputMode="numeric"
                value={shownPerHost}
                readOnly={readOnly}
                onChange={(e) => setPerHost(e.target.value)}
              />
            )}
          </Field>
          <Field
            label={t("admin.networkCeiling.perRun")}
            hint={t("admin.networkCeiling.perRunHint")}
          >
            {(props) => (
              <Input
                {...props}
                inputMode="numeric"
                value={shownPerRun}
                readOnly={readOnly}
                onChange={(e) => setPerRun(e.target.value)}
              />
            )}
          </Field>
          <Field
            label={t("admin.networkCeiling.webTools")}
            hint={t("admin.networkCeiling.webToolsHint")}
          >
            {(props) => (
              <Select
                {...props}
                value={shownTools}
                disabled={readOnly}
                onChange={(e) => setWebTools(e.target.value)}
              >
                <option value="">{t("admin.networkCeiling.inherit")}</option>
                <option value="allow">{t("admin.networkCeiling.allow")}</option>
                <option value="deny">{t("admin.networkCeiling.deny")}</option>
              </Select>
            )}
          </Field>
          <Field
            label={t("admin.networkCeiling.contact")}
            hint={t("admin.networkCeiling.contactHint")}
          >
            {(props) => (
              <Input
                {...props}
                value={shownContact}
                readOnly={readOnly}
                onChange={(e) => setContact(e.target.value)}
                placeholder="security@example.com"
              />
            )}
          </Field>
        </div>
        {canEdit && (
          <Button onClick={() => void save()}>
            {t("admin.networkCeiling.save")}
          </Button>
        )}
        {saved && (
          <p className="text-sm text-ok">{t("admin.networkCeiling.saved")}</p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Disclosure>
  );
}

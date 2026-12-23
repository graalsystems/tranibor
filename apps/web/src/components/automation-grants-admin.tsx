// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  LimitSentence,
  NO_LIMIT,
  OperationLimits,
  sent,
  type Draft,
} from "@/components/automation-grant-limits";
import { EmailsPicker, GroupsPicker } from "@/components/pickers/directory";
import {
  Badge,
  Button,
  ErrorNote,
  Field,
  Input,
  Select,
} from "@/components/ui";
import type { Automations } from "@/components/admin/automations";
import { ApiError, api } from "@/lib/api";
import { declaredArguments } from "@/lib/grant-limits";
import { useMessages } from "@/lib/i18n";
import type { AutomationGrant, GrantableConnector } from "@/lib/types";

/** The longest a grant lasts (ADR 0334 §10). */
const MAX_DAYS = 365;
const DEFAULT_DAYS = 90;
/** Above this many operations, the picker has a search field. */
const SEARCH_ABOVE = 10;

function day(offset: number): string {
  const when = new Date(Date.now() + offset * 86_400_000);
  return when.toISOString().slice(0, 10);
}

/**
 * An administrator grants a service connector's reads to named members' automations (ADR 0334 §10): the grants
 * with their state, what each operation is limited to and a revoke button, and a form that names a connector in its
 * own identity, its read operations (each with an optional limit of its arguments, set from fields that write the
 * argument constraint of ADR 0128, S108-08), the members and groups, and an expiry of at most a year. A write is
 * never offered; the API refuses what the form lets through, and the page says why. While the organisation's
 * `automations` is off (S102-10), the grants stay and the card says they take effect only once it is on.
 */
export function AutomationGrantsAdmin({
  org,
  automations,
}: {
  org: string;
  /** The organisation's `automations` (S102-10): `off`, the card says the grants wait for it. */
  automations?: Automations;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const list = useQuery({
    queryKey: ["automation-grants", org],
    queryFn: () => api.automationGrants(org),
    retry: false,
  });
  const [connector, setConnector] = useState("");
  const [picked, setPicked] = useState<Record<string, Draft>>({});
  const [search, setSearch] = useState("");
  // The arguments' types: the grantable list names them only, the connector's own page types them.
  const detail = useQuery({
    queryKey: ["automation-grant-arguments", org, connector],
    queryFn: () => api.orgConnector(org, connector),
    enabled: connector !== "",
    retry: false,
  });
  const [members, setMembers] = useState<string[]>([]);
  const [groups, setGroups] = useState<string[]>([]);
  const [expires, setExpires] = useState(day(DEFAULT_DAYS));
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (list.error)
    return <ErrorNote>{t("admin.automationGrants.error")}</ErrorNote>;
  const grantable: GrantableConnector[] = list.data?.grantable ?? [];
  const grants: AutomationGrant[] = list.data?.items ?? [];
  const canChange = list.data?.can_change ?? false;
  const chosen = grantable.find((c) => c.name === connector) ?? null;

  const needle = search.trim().toLowerCase();
  const shown = (chosen?.operations ?? []).filter(
    (o) =>
      o.name in picked ||
      `${o.name} ${o.description ?? ""}`.toLowerCase().includes(needle),
  );

  function declaredOf(operation: string) {
    const names =
      chosen?.operations.find((o) => o.name === operation)?.arguments ?? [];
    return declaredArguments(
      names,
      detail.data?.operations?.find((o) => o.name === operation)?.input_schema,
    );
  }

  function toggle(operation: string, on: boolean) {
    setPicked((current) => {
      const next = { ...current };
      if (on) next[operation] = next[operation] ?? NO_LIMIT;
      else delete next[operation];
      return next;
    });
  }

  async function refresh() {
    await client.invalidateQueries({ queryKey: ["automation-grants", org] });
  }

  async function submit() {
    setError(null);
    const operations = [];
    for (const [name, draft] of Object.entries(picked)) {
      const constraint = sent(draft, declaredOf(name));
      if (!constraint.ok) {
        setError(
          constraint.problem === "badJson"
            ? t("admin.automationGrants.badConstraint", { name })
            : t(`admin.automationGrants.limits.${constraint.problem}`, {
                name,
                argument: constraint.argument,
              }),
        );
        return;
      }
      operations.push({ name, arguments: constraint.schema });
    }
    setBusy(true);
    try {
      await api.createAutomationGrant(org, {
        connector,
        operations,
        members,
        groups,
        expires_at: new Date(`${expires}T23:59:00Z`).toISOString(),
        reason: reason.trim() || null,
      });
      setPicked({});
      setMembers([]);
      setGroups([]);
      setReason("");
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? (cause.problem.detail ?? cause.message)
          : t("admin.automationGrants.failed"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function revoke(grant: AutomationGrant) {
    setError(null);
    try {
      await api.revokeAutomationGrant(org, grant.id);
      await refresh();
    } catch {
      setError(t("admin.automationGrants.failed"));
    }
  }

  return (
    <div className="space-y-4 text-sm" data-testid="automation-grants">
      <p>{t("admin.automationGrants.intro")}</p>
      {automations === "off" ? (
        <p
          role="status"
          className="text-ink-muted"
          data-testid="automation-grants-off"
        >
          {t("admin.automationGrants.whenOff")}
        </p>
      ) : null}
      {error ? <ErrorNote>{error}</ErrorNote> : null}
      {grants.length === 0 ? (
        <p className="text-ink-muted">{t("admin.automationGrants.empty")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="text-left text-xs text-ink-muted">
              <tr>
                <th className="py-1 font-normal">
                  {t("admin.automationGrants.connector")}
                </th>
                <th className="py-1 font-normal">
                  {t("admin.automationGrants.operations")}
                </th>
                <th className="py-1 font-normal">
                  {t("admin.automationGrants.who")}
                </th>
                <th className="py-1 font-normal">
                  {t("admin.automationGrants.expires")}
                </th>
                <th className="py-1 font-normal">
                  {t("admin.automationGrants.state")}
                </th>
                <th className="py-1 font-normal" />
              </tr>
            </thead>
            <tbody>
              {grants.map((grant) => (
                <tr
                  key={grant.id}
                  className="border-t border-line align-top"
                  data-testid={`automation-grant-${grant.id}`}
                >
                  <td className="py-2 font-medium">{grant.connector}</td>
                  <td className="py-2">
                    <ul className="space-y-1">
                      {grant.operations.map((o) => (
                        <LimitSentence
                          key={o.name}
                          name={o.name}
                          schema={o.arguments}
                        />
                      ))}
                    </ul>
                  </td>
                  <td className="py-2">
                    {[...grant.members, ...grant.groups].join(", ")}
                  </td>
                  <td className="py-2">{grant.expires_at.slice(0, 10)}</td>
                  <td className="py-2">
                    <Badge
                      tone={grant.state === "live" ? "ok" : "warn"}
                      dot={false}
                    >
                      {t(`admin.automationGrants.stateValue.${grant.state}`)}
                    </Badge>
                  </td>
                  <td className="py-2">
                    {canChange && grant.state === "live" ? (
                      <Button size="sm" onClick={() => void revoke(grant)}>
                        {t("admin.automationGrants.revoke")}
                      </Button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {canChange ? (
        grantable.length === 0 ? (
          <p className="text-ink-muted">
            {t("admin.automationGrants.noneGrantable")}
          </p>
        ) : (
          <form
            className="space-y-3 border-t border-line pt-3"
            data-testid="automation-grant-form"
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
          >
            <p className="font-medium">
              {t("admin.automationGrants.formTitle")}
            </p>
            <Field label={t("admin.automationGrants.connector")}>
              {(props) => (
                <Select
                  {...props}
                  value={connector}
                  onChange={(event) => {
                    setConnector(event.target.value);
                    setPicked({});
                    setSearch("");
                  }}
                >
                  <option value="">
                    {t("admin.automationGrants.pickConnector")}
                  </option>
                  {grantable.map((c) => (
                    <option key={c.name} value={c.name}>
                      {c.title}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            {chosen ? (
              <fieldset className="space-y-2">
                <legend>{t("admin.automationGrants.operations")}</legend>
                {chosen.operations.length > SEARCH_ABOVE ? (
                  <Input
                    type="search"
                    aria-label={t("admin.automationGrants.search")}
                    placeholder={t("admin.automationGrants.search")}
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                    onKeyDown={(event) => {
                      // Enter in a search does not grant.
                      if (event.key === "Enter") event.preventDefault();
                    }}
                  />
                ) : null}
                {shown.length === 0 ? (
                  <p role="status" className="text-ink-muted">
                    {t("admin.automationGrants.noMatch")}
                  </p>
                ) : null}
                {shown.map((operation) => {
                  const draft = picked[operation.name];
                  return (
                    <div key={operation.name} className="space-y-1">
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={draft !== undefined}
                          onChange={(event) =>
                            toggle(operation.name, event.target.checked)
                          }
                        />
                        <span className="font-mono">{operation.name}</span>
                        <span className="text-ink-muted">
                          {operation.description ||
                            (draft
                              ? t("admin.automationGrants.undescribed")
                              : t("admin.automationGrants.noDescription"))}
                        </span>
                      </label>
                      {draft ? (
                        <OperationLimits
                          operation={operation.name}
                          declared={declaredOf(operation.name)}
                          reading={
                            detail.data
                              ? "done"
                              : detail.error
                                ? "error"
                                : "loading"
                          }
                          draft={draft}
                          onChange={(next) =>
                            setPicked((current) => ({
                              ...current,
                              [operation.name]: next,
                            }))
                          }
                        />
                      ) : null}
                    </div>
                  );
                })}
              </fieldset>
            ) : null}
            <Field label={t("admin.automationGrants.members")}>
              {(props) => (
                <EmailsPicker
                  {...props}
                  org={org}
                  value={members}
                  onChange={setMembers}
                />
              )}
            </Field>
            <Field label={t("admin.automationGrants.groups")}>
              {(props) => (
                <GroupsPicker
                  {...props}
                  org={org}
                  value={groups}
                  onChange={setGroups}
                />
              )}
            </Field>
            <Field label={t("admin.automationGrants.expires")}>
              {(props) => (
                <Input
                  {...props}
                  type="date"
                  min={day(1)}
                  max={day(MAX_DAYS)}
                  value={expires}
                  onChange={(event) => setExpires(event.target.value)}
                />
              )}
            </Field>
            <Field label={t("admin.automationGrants.reason")}>
              {(props) => (
                <Input
                  {...props}
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                />
              )}
            </Field>
            <Button
              type="submit"
              disabled={busy || !connector || Object.keys(picked).length === 0}
            >
              {t("admin.automationGrants.grant")}
            </Button>
          </form>
        )
      ) : null}
    </div>
  );
}

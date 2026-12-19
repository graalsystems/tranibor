// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { EmailsPicker, GroupsPicker } from "@/components/pickers/directory";
import {
  Badge,
  Button,
  ErrorNote,
  Field,
  Input,
  Select,
  Textarea,
} from "@/components/ui";
import type { Automations } from "@/components/admin/automations";
import { ApiError, api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { AutomationGrant, GrantableConnector } from "@/lib/types";

/** The longest a grant lasts (ADR 0334 §10). */
const MAX_DAYS = 365;
const DEFAULT_DAYS = 90;

function day(offset: number): string {
  const when = new Date(Date.now() + offset * 86_400_000);
  return when.toISOString().slice(0, 10);
}

/**
 * An administrator grants a service connector's reads to named members' automations (ADR 0334 §10): the grants
 * with their state and a revoke button, and a form that names a connector in its own identity, its read
 * operations (each with an optional argument constraint, ADR 0128), the members and groups, and an expiry of
 * at most a year. A write is never offered; the API refuses what the form lets through, and the page says why. While
 * the organisation's `automations` is off (S102-10), the grants stay and the card says they take effect only once it
 * is on.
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
  const [picked, setPicked] = useState<Record<string, string>>({});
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

  function toggle(operation: string, on: boolean) {
    setPicked((current) => {
      const next = { ...current };
      if (on) next[operation] = next[operation] ?? "";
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
    for (const [name, text] of Object.entries(picked)) {
      let constraint: Record<string, unknown> | null = null;
      if (text.trim()) {
        try {
          constraint = JSON.parse(text) as Record<string, unknown>;
        } catch {
          setError(t("admin.automationGrants.badConstraint", { name }));
          return;
        }
      }
      operations.push({ name, arguments: constraint });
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
        <p role="status" className="text-ink-muted" data-testid="automation-grants-off">
          {t("admin.automationGrants.whenOff")}
        </p>
      ) : null}
      {error ? <ErrorNote>{error}</ErrorNote> : null}
      {grants.length === 0 ? (
        <p className="text-ink-muted">{t("admin.automationGrants.empty")}</p>
      ) : (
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
                  {grant.operations
                    .map((o) =>
                      o.arguments
                        ? t("admin.automationGrants.constrained", {
                            name: o.name,
                          })
                        : o.name,
                    )
                    .join(", ")}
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
                {chosen.operations.map((operation) => (
                  <div key={operation.name} className="space-y-1">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={operation.name in picked}
                        onChange={(event) =>
                          toggle(operation.name, event.target.checked)
                        }
                      />
                      <span className="font-mono">{operation.name}</span>
                      {operation.description ? (
                        <span className="text-ink-muted">
                          {operation.description}
                        </span>
                      ) : null}
                    </label>
                    {operation.name in picked ? (
                      <Textarea
                        aria-label={t("admin.automationGrants.constraintFor", {
                          name: operation.name,
                        })}
                        placeholder={t(
                          "admin.automationGrants.constraintHint",
                          {
                            names:
                              (operation.arguments ?? []).join(", ") || "—",
                          },
                        )}
                        value={picked[operation.name]}
                        onChange={(event) =>
                          setPicked((current) => ({
                            ...current,
                            [operation.name]: event.target.value,
                          }))
                        }
                      />
                    ) : null}
                  </div>
                ))}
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

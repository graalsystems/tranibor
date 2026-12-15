// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState, type ReactNode } from "react";
import { STAGE_ROLES } from "@/components/model-catalogue";
import {
  Button,
  ErrorNote,
  Input,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  BUDGET_ROLES,
  PLATFORM_DEFAULTS,
  SIZES,
  fieldKey,
  mapServerErrors,
  mergeFormInto,
  toFormValues,
  validate,
} from "@/lib/policy-ceiling-form";

type Values = Record<string, string>;

type CellProps = {
  name: string;
  label: string;
  unit?: string;
  placeholder?: string;
  value: string;
  error?: string;
  readOnly: boolean;
  onChange: (name: string, text: string) => void;
};

/** One number: empty means "no cap"; the placeholder shows what the platform applies without a cap. */
function Cell({
  name,
  label,
  unit,
  placeholder,
  value,
  error,
  readOnly,
  onChange,
}: CellProps) {
  const { t } = useMessages();
  const messageId = `${name}-error`;
  return (
    <div>
      <div className="flex items-center gap-1.5">
        <Input
          aria-label={label}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? messageId : undefined}
          inputMode="decimal"
          className="w-24"
          value={value}
          readOnly={readOnly}
          placeholder={placeholder ?? t("admin.ceilingForm.noCap")}
          onChange={(e) => onChange(name, e.target.value)}
        />
        {unit && <span className="text-xs text-ink-muted">{unit}</span>}
      </div>
      {error && (
        <p id={messageId} className="mt-1 text-xs text-danger-text">
          {error}
        </p>
      )}
    </div>
  );
}

function Section({
  title,
  children,
  explain,
}: {
  title: string;
  explain: string;
  children: ReactNode;
}) {
  return (
    <section className="space-y-2 border-t border-line pt-3" aria-label={title}>
      <h3 className="text-sm font-medium">{title}</h3>
      <p className="text-xs text-ink-muted">{explain}</p>
      {children}
    </section>
  );
}

const ROLE_LABEL = (role: string, t: (key: MessageKey) => string) =>
  role === "default" ? t("admin.ceilingForm.defaultRole") : role;

/**
 * The structured form of the policy ceiling (S42-08). Every field is a cap: empty means no cap and
 * leaves the key out of what is saved. Saving reads the ceiling again and replaces only what the form
 * owns, so the network card, the raw JSON and another administrator are never erased.
 */
export function PolicyCeilingForm({
  org,
  stored,
  canEdit,
  saved,
  onSaved,
  onEdited,
}: {
  org: string;
  stored: Record<string, unknown> | null | undefined;
  canEdit: boolean;
  /** Whether the last save went through; held by the parent, because a save re-keys (remounts) this form. */
  saved: boolean;
  onSaved: () => Promise<void>;
  onEdited: () => void;
}) {
  const { t } = useMessages();
  const [edits, setEdits] = useState<Values>({});
  const [serverFields, setServerFields] = useState<Values>({});
  const [general, setGeneral] = useState<string[]>([]);
  const [tried, setTried] = useState(false);
  const values: Values = { ...toFormValues(stored), ...edits };
  const local = validate(values);
  const errors: Values = { ...(tried ? local : {}), ...serverFields };
  const readOnly = !canEdit;

  function change(name: string, text: string) {
    setEdits((current) => ({ ...current, [name]: text }));
    setServerFields(({ [name]: _gone, ...rest }) => rest);
    onEdited();
  }

  const cell = (
    path: string[],
    label: string,
    unit?: string,
    placeholder?: string,
  ) => {
    const name = fieldKey(path);
    return (
      <Cell
        name={name}
        label={label}
        unit={unit}
        placeholder={placeholder}
        value={values[name] ?? ""}
        error={errors[name]}
        readOnly={readOnly}
        onChange={change}
      />
    );
  };
  const num = (n: number) => t("admin.ceilingForm.platform", { n });

  async function save() {
    setTried(true);
    onEdited();
    setGeneral([]);
    setServerFields({});
    if (Object.keys(local).length) return;
    try {
      // Read the ceiling again: the network card, the raw JSON or another administrator may have changed the rest.
      const fresh = await api.policyCeiling(org);
      const merged = mergeFormInto(fresh.ceiling, values);
      await api.putPolicyCeiling(
        org,
        Object.keys(merged).length ? merged : null,
      );
      setEdits({});
      setTried(false);
      await onSaved();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 422) {
        const mapped = mapServerErrors(cause.problem.errors);
        setServerFields(mapped.fields);
        setGeneral(
          mapped.general.length || Object.keys(mapped.fields).length
            ? mapped.general
            : [cause.message],
        );
      } else
        setGeneral([
          cause instanceof Error
            ? cause.message
            : t("admin.policyCeiling.refused"),
        ]);
    }
  }

  return (
    <div className="space-y-4" data-testid="policy-ceiling-form">
      <p className="text-ink-muted">{t("admin.ceilingForm.intro", { org })}</p>

      <Section
        title={t("admin.ceilingForm.budgets")}
        explain={t("admin.ceilingForm.budgetsExplain")}
      >
        <p className="text-xs font-medium">
          {t("admin.ceilingForm.perTicket")}
        </p>
        <div className="flex flex-wrap gap-3">
          {SIZES.map((size) => (
            <div key={size} className="space-y-1">
              <span className="text-xs text-ink-muted">
                {t("admin.ceilingForm.size", { size })}
              </span>
              {cell(
                ["budgets", "ticket_usd", size],
                t("admin.ceilingForm.ticketBudget", { size }),
                "$",
                num(PLATFORM_DEFAULTS.ticket_usd[size]),
              )}
            </div>
          ))}
        </div>
        <details className="rounded border border-line px-3 py-2">
          <summary className="cursor-pointer text-xs font-medium">
            {t("admin.ceilingForm.perStage")}
          </summary>
          <p className="my-2 text-xs text-ink-muted">
            {t("admin.ceilingForm.perStageExplain")}
          </p>
          <Table>
            <THead>
              <TR>
                <TH>{t("admin.ceilingForm.role")}</TH>
                {SIZES.map((size) => (
                  <TH key={size}>{size}</TH>
                ))}
              </TR>
            </THead>
            <TBody>
              {BUDGET_ROLES.map((role) => (
                <TR key={role}>
                  <TD>{ROLE_LABEL(role, t)}</TD>
                  {SIZES.map((size) => (
                    <TD key={size}>
                      {cell(
                        ["budgets", "stage_usd", role, size],
                        t("admin.ceilingForm.stageBudget", { role, size }),
                        "$",
                        num(PLATFORM_DEFAULTS.stage_usd[size]),
                      )}
                    </TD>
                  ))}
                </TR>
              ))}
            </TBody>
          </Table>
        </details>
        <p className="text-xs font-medium">{t("admin.ceilingForm.perRole")}</p>
        <Table>
          <THead>
            <TR>
              <TH>{t("admin.ceilingForm.role")}</TH>
              <TH>{t("admin.ceilingForm.maxTurns")}</TH>
              <TH>{t("admin.ceilingForm.maxMinutes")}</TH>
            </TR>
          </THead>
          <TBody>
            {BUDGET_ROLES.map((role) => (
              <TR key={role}>
                <TD>{ROLE_LABEL(role, t)}</TD>
                <TD>
                  {cell(
                    ["budgets", "max_turns", role],
                    t("admin.ceilingForm.maxTurnsOf", { role }),
                    t("admin.ceilingForm.unit.turns"),
                    num(PLATFORM_DEFAULTS.max_turns),
                  )}
                </TD>
                <TD>
                  {cell(
                    ["budgets", "max_minutes", role],
                    t("admin.ceilingForm.maxMinutesOf", { role }),
                    t("admin.ceilingForm.unit.min"),
                    num(PLATFORM_DEFAULTS.max_minutes),
                  )}
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="space-y-1 text-xs">
            <span className="font-medium">
              {t("admin.ceilingForm.toolCalls")}
            </span>
            {cell(
              ["budgets", "tool_calls_per_run"],
              t("admin.ceilingForm.toolCalls"),
              t("admin.ceilingForm.unit.calls"),
            )}
          </label>
          <label className="space-y-1 text-xs">
            <span className="font-medium">
              {t("admin.ceilingForm.dailyProject")}
            </span>
            {cell(
              ["budgets", "daily_project_usd"],
              t("admin.ceilingForm.dailyProject"),
              t("admin.ceilingForm.unit.perDay"),
            )}
          </label>
          <label className="space-y-1 text-xs">
            <span className="font-medium">
              {t("admin.ceilingForm.monthlyOrg")}
            </span>
            {cell(
              ["budgets", "monthly_org_usd"],
              t("admin.ceilingForm.monthlyOrg"),
              t("admin.ceilingForm.unit.perMonth"),
            )}
          </label>
        </div>
      </Section>

      <Section
        title={t("admin.ceilingForm.attempts")}
        explain={t("admin.ceilingForm.attemptsExplain")}
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1 text-xs">
            <span className="font-medium">
              {t("admin.ceilingForm.defaultAttempts")}
            </span>
            {cell(
              ["attempts", "default_max"],
              t("admin.ceilingForm.defaultAttemptsLabel"),
              t("admin.ceilingForm.unit.tries"),
              num(PLATFORM_DEFAULTS.attempts_default_max),
            )}
          </label>
          <label className="space-y-1 text-xs">
            <span className="font-medium">
              {t("admin.ceilingForm.dodIterations")}
            </span>
            {cell(
              ["attempts", "dod_iterations"],
              t("admin.ceilingForm.dodIterations"),
              t("admin.ceilingForm.unit.rounds"),
              num(PLATFORM_DEFAULTS.dod_iterations),
            )}
          </label>
        </div>
        <details className="rounded border border-line px-3 py-2">
          <summary className="cursor-pointer text-xs font-medium">
            {t("admin.ceilingForm.attemptsPerRole")}
          </summary>
          <div className="mt-2 grid gap-3 sm:grid-cols-3">
            {STAGE_ROLES.map((role) => (
              <label key={role} className="space-y-1 text-xs">
                <span className="font-medium">{role}</span>
                {cell(
                  ["attempts", "by_role", role],
                  t("admin.ceilingForm.attemptsOf", { role }),
                  t("admin.ceilingForm.unit.tries"),
                )}
              </label>
            ))}
          </div>
        </details>
      </Section>

      <Section
        title={t("admin.ceilingForm.scope")}
        explain={t("admin.ceilingForm.scopeExplain")}
      >
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="space-y-1 text-xs">
            <span className="font-medium">
              {t("admin.ceilingForm.autoGrant")}
            </span>
            {cell(
              ["scope", "auto_grant_max_files"],
              t("admin.ceilingForm.autoGrant"),
              t("admin.ceilingForm.unit.files"),
              num(PLATFORM_DEFAULTS.auto_grant_max_files),
            )}
          </label>
          <label className="space-y-1 text-xs">
            <span className="font-medium">
              {t("admin.ceilingForm.diffFiles")}
            </span>
            {cell(
              ["delivery", "scope", "max_diff_files"],
              t("admin.ceilingForm.diffFiles"),
              t("admin.ceilingForm.unit.files"),
              num(PLATFORM_DEFAULTS.max_diff_files),
            )}
          </label>
          <label className="space-y-1 text-xs">
            <span className="font-medium">
              {t("admin.ceilingForm.diffLines")}
            </span>
            {cell(
              ["delivery", "scope", "max_diff_lines"],
              t("admin.ceilingForm.diffLines"),
              t("admin.ceilingForm.unit.lines"),
              num(PLATFORM_DEFAULTS.max_diff_lines),
            )}
          </label>
        </div>
      </Section>

      <Section
        title={t("admin.ceilingForm.findings")}
        explain={t("admin.ceilingForm.findingsExplain")}
      >
        <label className="block space-y-1 text-xs">
          <span className="font-medium">
            {t("admin.ceilingForm.findingsPerRun")}
          </span>
          {cell(
            ["findings", "max_per_run"],
            t("admin.ceilingForm.findingsPerRun"),
            t("admin.ceilingForm.unit.findings"),
            num(PLATFORM_DEFAULTS.findings_max_per_run),
          )}
        </label>
      </Section>

      {canEdit && (
        <div className="flex items-center gap-3">
          <Button onClick={() => void save()}>
            {t("admin.ceilingForm.save")}
          </Button>
          {saved && (
            <span className="text-sm text-ok">
              {t("admin.ceilingForm.saved")}
            </span>
          )}
        </div>
      )}
      {tried && Object.keys(local).length > 0 && (
        <ErrorNote>{t("admin.ceilingForm.fixFields")}</ErrorNote>
      )}
      {general.map((message) => (
        <ErrorNote key={message}>{message}</ErrorNote>
      ))}
    </div>
  );
}

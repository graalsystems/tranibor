// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { GroupsPicker } from "@/components/pickers/directory";
import { Alert, Button, Card, Field, Input, ReadState, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  formOf,
  isFormError,
  policyOf,
  type SpacePolicyForm,
  type SpacePolicyFormError,
} from "@/lib/space-policy-form";
import type { SpacePolicy } from "@/lib/types";

const PROBLEMS: Record<SpacePolicyFormError["problem"], MessageKey> = {
  amount: "admin.spaces.notAnAmount",
  days: "admin.spaces.notDays",
};

/**
 * The organisation's policy of its members' spaces (ADR 0348 §6): who may spend in their space, the monthly cap per
 * person and the cap of one run, the network, memory, a personal runner, a lent subscription, a search engine that
 * may reuse queries (ADR 0386), and how long runs, discussions and a frozen space are kept. Each space's own policy is
 * derived from it when it is saved.
 */
export function SpacePolicyCard({ org, canEdit }: { org: string; canEdit: boolean }) {
  const { t } = useMessages();
  const policy = useQuery({
    queryKey: ["space-policy", org],
    queryFn: () => api.spacePolicy(org),
    enabled: !!org && canEdit,
  });
  return (
    <Card title={t("admin.spaces.policyTitle")} data-testid="space-policy">
      {!canEdit ? (
        <p className="text-sm text-ink-muted">{t("admin.spaces.adminOnly")}</p>
      ) : !policy.data ? (
        <ReadState lecture={policy} quoi={t("admin.spaces.policyReading")} />
      ) : (
        // Keyed by what was read: a save that changed the stored policy starts the form again from it.
        <PolicyForm key={JSON.stringify(policy.data)} org={org} policy={policy.data} />
      )}
    </Card>
  );
}

function PolicyForm({ org, policy }: { org: string; policy: SpacePolicy }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [form, setForm] = useState<SpacePolicyForm>(() => formOf(policy));
  const [invalid, setInvalid] = useState<SpacePolicyFormError | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const set = <K extends keyof SpacePolicyForm>(key: K, value: SpacePolicyForm[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
    setSaved(false);
  };
  const problem = (field: keyof SpacePolicyForm) =>
    invalid?.field === field ? t(PROBLEMS[invalid.problem]) : undefined;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    const body = policyOf(form);
    if (isFormError(body)) {
      setInvalid(body);
      return;
    }
    setInvalid(null);
    setBusy(true);
    try {
      const stored = await api.putSpacePolicy(org, body);
      client.setQueryData(["space-policy", org], stored);
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("admin.spaces.notSaved"));
    } finally {
      setBusy(false);
    }
  }

  const toggle = (key: "memory" | "runner" | "lent" | "searchReuse", label: MessageKey, hint?: MessageKey) => (
    <div>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={form[key]}
          onChange={(event) => set(key, event.target.checked)}
          aria-describedby={hint ? `space-policy-${key}-hint` : undefined}
        />
        {t(label)}
      </label>
      {hint && (
        <p id={`space-policy-${key}-hint`} className="ml-6 text-xs text-ink-muted">
          {t(hint)}
        </p>
      )}
    </div>
  );

  return (
    <form className="grid gap-4 sm:grid-cols-2" onSubmit={(event) => void submit(event)} noValidate>
      <Field label={t("admin.spaces.audience")} hint={t("admin.spaces.audienceHint")} className="sm:col-span-2">
        {(props) => (
          <GroupsPicker
            {...props}
            org={org}
            value={form.audience}
            onChange={(groups) => set("audience", groups)}
            extra={[{ value: "@members", label: t("assistants.audience.members") }]}
          />
        )}
      </Field>
      <Field label={t("admin.spaces.monthCap")} hint={t("admin.spaces.monthCapHint")} error={problem("monthCap")}>
        {(props) => (
          <Input {...props} inputMode="decimal" value={form.monthCap} onChange={(e) => set("monthCap", e.target.value)} />
        )}
      </Field>
      <Field label={t("admin.spaces.runCap")} hint={t("admin.spaces.runCapHint")} error={problem("runCap")}>
        {(props) => (
          <Input {...props} inputMode="decimal" value={form.runCap} onChange={(e) => set("runCap", e.target.value)} />
        )}
      </Field>
      <Field label={t("admin.spaces.allow")} hint={t("admin.spaces.allowHint")}>
        {(props) => <Textarea {...props} rows={3} value={form.allow} onChange={(e) => set("allow", e.target.value)} />}
      </Field>
      <Field label={t("admin.spaces.deny")} hint={t("admin.spaces.denyHint")}>
        {(props) => <Textarea {...props} rows={3} value={form.deny} onChange={(e) => set("deny", e.target.value)} />}
      </Field>
      <fieldset className="space-y-2 sm:col-span-2">
        <legend className="text-xs font-medium text-ink-muted">{t("admin.spaces.allowed")}</legend>
        {toggle("memory", "admin.spaces.memory")}
        {toggle("runner", "admin.spaces.runner")}
        {toggle("lent", "admin.spaces.lent")}
        {toggle("searchReuse", "admin.spaces.searchReuse", "admin.spaces.searchReuseHint")}
      </fieldset>
      <Field label={t("admin.spaces.runRetention")} error={problem("runRetention")}>
        {(props) => (
          <Input {...props} inputMode="numeric" value={form.runRetention} onChange={(e) => set("runRetention", e.target.value)} />
        )}
      </Field>
      <Field
        label={t("admin.spaces.discussionRetention")}
        hint={t("admin.spaces.discussionRetentionHint")}
        error={problem("discussionRetention")}
      >
        {(props) => (
          <Input
            {...props}
            inputMode="numeric"
            value={form.discussionRetention}
            onChange={(e) => set("discussionRetention", e.target.value)}
          />
        )}
      </Field>
      <Field
        label={t("admin.spaces.frozenRetention")}
        hint={t("admin.spaces.frozenRetentionHint")}
        error={problem("frozenRetention")}
      >
        {(props) => (
          <Input
            {...props}
            inputMode="numeric"
            value={form.frozenRetention}
            onChange={(e) => set("frozenRetention", e.target.value)}
          />
        )}
      </Field>
      <div className="space-y-2 sm:col-span-2">
        {error && <Alert tone="danger">{error}</Alert>}
        {saved && <Alert tone="ok">{t("admin.spaces.saved")}</Alert>}
        <Button type="submit" tone="primary" disabled={busy}>
          {t("admin.spaces.save")}
        </Button>
      </div>
    </form>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { GroupsPicker } from "@/components/pickers/directory";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, ErrorNote, Field } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { OrgConnector } from "@/lib/types";

/**
 * Who manages and who uses the connector (ADR 0279): two lists of groups, the organisation's own (the
 * suggestions) or the identity provider's. Members of the first configure THIS connector; the second, when
 * it names a group, offers the tools to the people in it alone. Only an organisation administrator saves
 * them: the API says no to anyone else, and the refusal shows here.
 */
export function ConnectorAccess({
  org,
  instance,
}: {
  org: string;
  instance: OrgConnector;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const managers = instance.manager_groups ?? [];
  const users = instance.user_groups ?? [];
  const [managed, setManaged] = useState(managers);
  const [used, setUsed] = useState(users);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const changed =
    managed.join(",") !== managers.join(",") ||
    used.join(",") !== users.join(",");
  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.updateOrgConnector(org, instance.name, {
        manager_groups: managed,
        user_groups: used,
      });
      await client.invalidateQueries({ queryKey: ["org-connectors", org] });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.refused"),
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="space-y-2"
      data-testid={`connector-access-${instance.name}`}
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <Field label={t("admin.connectors.access.managedBy")}>
        {(props) => (
          <GroupsPicker
            {...props}
            org={org}
            value={managed}
            placeholder={t("admin.connectors.access.managedByHint")}
            onChange={setManaged}
          />
        )}
      </Field>
      <Field label={t("admin.connectors.access.usedBy")}>
        {(props) => (
          <GroupsPicker
            {...props}
            org={org}
            value={used}
            placeholder={t("admin.connectors.access.usedByHint")}
            onChange={setUsed}
          />
        )}
      </Field>
      <p className="max-w-3xl text-xs text-ink-muted">
        {t("admin.connectors.access.help")}
      </p>
      <Button
        size="sm"
        tone="primary"
        type="submit"
        disabled={busy || !changed}
      >
        {t("admin.connectors.access.save")}
      </Button>
      {error && <ErrorNote>{error}</ErrorNote>}
    </form>
  );
}

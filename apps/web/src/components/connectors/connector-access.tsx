// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { groupsOf } from "@/components/assistants/install-assistant";
import { Button, ErrorNote, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { OrgConnector } from "@/lib/types";

/** `a, b` as the lists a connector keeps, each slug once, in the order typed. */
export function slugsOf(text: string): string[] {
  return [...new Set(groupsOf(text))];
}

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
  const managers = (instance.manager_groups ?? []).join(", ");
  const users = (instance.user_groups ?? []).join(", ");
  const [managed, setManaged] = useState(managers);
  const [used, setUsed] = useState(users);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const known = useQuery({
    queryKey: ["org-groups", org],
    queryFn: () => api.orgGroups(org),
    retry: false,
  });
  const list = `connector-groups-${instance.name}`;
  const changed = managed.trim() !== managers || used.trim() !== users;
  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.updateOrgConnector(org, instance.name, {
        manager_groups: slugsOf(managed),
        user_groups: slugsOf(used),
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
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("admin.connectors.access.managedBy")}
        </span>
        <Input
          className="w-full"
          list={list}
          value={managed}
          placeholder={t("admin.connectors.access.managedByHint")}
          onChange={(event) => setManaged(event.target.value)}
        />
      </label>
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("admin.connectors.access.usedBy")}
        </span>
        <Input
          className="w-full"
          list={list}
          value={used}
          placeholder={t("admin.connectors.access.usedByHint")}
          onChange={(event) => setUsed(event.target.value)}
        />
      </label>
      <datalist id={list}>
        {(known.data?.items ?? []).map((group) => (
          <option key={group.slug} value={group.slug}>
            {group.name}
          </option>
        ))}
      </datalist>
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

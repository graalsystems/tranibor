// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Field, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { IndexFields } from "@/lib/knowledge";

/** The connector kind an external base reads through (ADR 0291). */
export const INDEX_CONNECTOR_KIND = "knowledge-index";

/**
 * Where an external base points (ADR 0291): the organisation's `knowledge-index` connector, the index's
 * project, optional source and container filters, and the principal every member holds in the index. Shared
 * by the creation form and by the base's page. Without a connector there is nothing to choose: the
 * sentence says so and leads to the connectors page, instead of an empty select.
 */
export function KnowledgeIndexFields({
  org,
  value,
  onChange,
  disabled = false,
}: {
  org: string;
  value: IndexFields;
  onChange: (next: IndexFields) => void;
  disabled?: boolean;
}) {
  const { t } = useMessages();
  const connectors = useQuery({
    queryKey: ["connectors", org, INDEX_CONNECTOR_KIND],
    queryFn: () =>
      api.orgConnectors(org, {
        kind: INDEX_CONNECTOR_KIND,
        limit: 200,
        summary: true,
      }),
  });
  const names = (connectors.data?.items ?? []).map((c) => c.name);
  // A base may name a connector that was deleted since: keep it visible so saving does not silently change it.
  const known = value.connector === "" || names.includes(value.connector);
  return (
    <div
      className="grid gap-3 sm:grid-cols-2"
      data-testid="knowledge-index-fields"
    >
      <div className="sm:col-span-2">
        {connectors.isPending ? (
          <p className="text-xs text-ink-muted">
            {t("shell.knowledge.connectorReading")}
          </p>
        ) : names.length === 0 && value.connector === "" ? (
          <p className="text-sm" data-testid="knowledge-no-index-connector">
            {t("shell.knowledge.connectorNone")}{" "}
            <Link
              href="/connectors/installed/new?type=knowledge-index/ecphoria"
              className="underline"
            >
              {t("shell.knowledge.connectorDeclare")}
            </Link>
          </p>
        ) : (
          <Field label={t("shell.knowledge.connector")}>
            {(props) => (
              <Select
                {...props}
                required
                disabled={disabled}
                value={value.connector}
                onChange={(e) =>
                  onChange({ ...value, connector: e.target.value })
                }
              >
                <option value="">{t("shell.knowledge.connectorPick")}</option>
                {!known && (
                  <option value={value.connector}>
                    {t("partsA.knowledgeExternal.connectorDeleted", {
                      name: value.connector,
                    })}
                  </option>
                )}
                {names.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        )}
      </div>
      <Field
        label={t("shell.knowledge.indexProject")}
        hint={t("shell.knowledge.indexProjectHelp")}
      >
        {(props) => (
          <Input
            {...props}
            required
            disabled={disabled}
            value={value.project}
            onChange={(e) => onChange({ ...value, project: e.target.value })}
            placeholder="kb"
          />
        )}
      </Field>
      <Field
        label={t("shell.knowledge.everyone")}
        hint={t("shell.knowledge.everyoneHelp")}
      >
        {(props) => (
          <Input
            {...props}
            disabled={disabled}
            value={value.everyone}
            onChange={(e) => onChange({ ...value, everyone: e.target.value })}
            placeholder="org:all"
          />
        )}
      </Field>
      <Field
        label={t("shell.knowledge.indexSources")}
        hint={t("shell.knowledge.indexSourcesHelp")}
      >
        {(props) => (
          <Input
            {...props}
            disabled={disabled}
            value={value.sources}
            onChange={(e) => onChange({ ...value, sources: e.target.value })}
            placeholder="confluence, sharepoint"
          />
        )}
      </Field>
      <Field
        label={t("shell.knowledge.indexContainers")}
        hint={t("shell.knowledge.indexContainersHelp")}
      >
        {(props) => (
          <Input
            {...props}
            disabled={disabled}
            value={value.containers}
            onChange={(e) => onChange({ ...value, containers: e.target.value })}
            placeholder="ENG, OPS"
          />
        )}
      </Field>
    </div>
  );
}

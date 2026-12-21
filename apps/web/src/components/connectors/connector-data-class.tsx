// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ClassifyField, useClassName, useDefaultClass, useIsOrgAdmin } from "@/components/data-class-field";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { ConnectorOperation, OrgConnector } from "@/lib/types";

/**
 * The class of data a connector serves (ADR 0351 §3): the administrator's value wins, in either direction. The
 * class the server declares is shown beside it, and choosing below it is warned, never refused.
 */
export function ConnectorDataClass({ org, instance }: { org: string; instance: OrgConnector }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const name = useClassName();
  const canEdit = useIsOrgAdmin();
  const fallback = useDefaultClass();
  return (
    <ClassifyField
      label={t("partsB.dataClassField.label")}
      testId={`connector-data-class-${instance.name}`}
      stored={instance.data_class}
      unset={t("partsB.dataClassField.unset", { class: name(fallback) })}
      declared={instance.data_class_declared}
      canEdit={canEdit}
      onSave={async (value) => {
        await api.updateOrgConnector(org, instance.name, { data_class: value });
        await client.invalidateQueries({ queryKey: ["org-connectors", org] });
      }}
    />
  );
}

/** An operation's own class, or the connector's when it has none. */
export function OperationDataClass({
  org,
  connector,
  operation,
}: {
  org: string;
  connector: string;
  operation: ConnectorOperation;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const canEdit = useIsOrgAdmin();
  return (
    <div className="sm:col-span-3">
      <ClassifyField
        label={t("partsB.dataClassField.operationLabel", { name: operation.name })}
        testId={`operation-data-class-${operation.name}`}
        stored={operation.data_class}
        unset={t("partsB.dataClassField.sameAsConnector")}
        canEdit={canEdit}
        onSave={async (value) => {
          await api.updateConnectorOperation(org, connector, operation.name, { data_class: value });
          await client.invalidateQueries({ queryKey: ["org-connectors", org] });
        }}
      />
    </div>
  );
}

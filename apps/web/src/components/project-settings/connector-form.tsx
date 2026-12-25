// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { ProjectRepositories } from "@/components/project-settings/project-repositories";
import {
  ProcedurePanel,
  useProcedure,
} from "@/components/procedures/procedure-panel";
import {
  SchemaForm,
  missingFields,
  type JsonSchema,
} from "@/components/schema-form";
import {
  EMPTY_DRAFT,
  AddKey,
  SecretField,
  inSlotOrder,
  bodyOfDrafts,
  problemOfDraft,
  type SecretDraft,
} from "@/components/secret-field";
import { Button, Select } from "@/components/ui";
import {
  followsProject,
  proposedConfig,
  repositoryFromProject,
  type ProjectConfigLike,
} from "@/lib/connector-repository";
import {
  connectorTarget,
  presetOfMcpUrl,
  withFieldHelp,
} from "@/lib/procedures";
import type { ConnectorDto, ConnectorType } from "@/lib/types";
import { useMessages } from "@/lib/i18n";

export type ConnectorBody = {
  type: string;
  config: Record<string, unknown>;
  secret_refs: Record<string, string>;
  secret_values: Record<string, string>;
};

/**
 * The type, its configuration drawn from its schema, and its secrets (ADR 0058). A secret that is
 * already set is replaced or cleared on the spot (its own call, the value never comes back); one
 * that is not is typed here and goes with Save. The references already held are sent again, since a
 * save replaces them; a stored value the body does not name is kept by the API.
 */
export function ConnectorForm({
  types,
  actuel,
  project,
  onSave,
  onSecret,
  onClearSecret,
}: {
  types: ConnectorType[];
  /** The project the connector is for: its repositories are taken from it, not asked again (ADR 0298). */
  project?: { id?: string; slug?: string; config: ProjectConfigLike };
  actuel?: ConnectorDto;
  onSave: (body: ConnectorBody) => Promise<void>;
  onSecret: (field: string, draft: SecretDraft) => Promise<void>;
  onClearSecret: (field: string) => Promise<void>;
}) {
  const { t } = useMessages();
  const [type, setType] = useState(actuel?.type ?? types[0]?.type ?? "");
  const [config, setConfig] = useState<Record<string, unknown>>(
    actuel?.config ?? proposedConfig(types[0]?.type ?? "", project?.config),
  );
  // The person asked to name a repository other than the project's.
  const [override, setOverride] = useState(false);
  const [secrets, setSecrets] = useState<Record<string, SecretDraft>>({});
  // One save at a time: a second click sent the same connector twice, and the second write was refused.
  const [saving, setSaving] = useState(false);
  const choisi = types.find((candidate) => candidate.type === type);
  const schema = (choisi?.config_schema ?? {
    type: "object",
    properties: {},
  }) as JsonSchema;
  const from = repositoryFromProject(schema, project?.config);
  const inherited = !override && followsProject(config, from) ? from : null;
  // What the project fills is neither drawn nor sent: the connector follows the project.
  const drawnSchema: JsonSchema = inherited
    ? {
        ...schema,
        properties: Object.fromEntries(
          Object.entries(schema.properties ?? {}).filter(
            ([name]) => name !== inherited.key,
          ),
        ),
      }
    : schema;
  const sent = inherited
    ? Object.fromEntries(
        Object.entries(config).filter(([name]) => name !== inherited.key),
      )
    : config;
  const asked = choisi
    ? {
        target: connectorTarget(choisi.kind, choisi.type),
        preset: choisi.kind === "mcp" ? presetOfMcpUrl(config.url) : undefined,
        project: project?.id,
      }
    : {};
  // What to put in each field, from the procedure: beside the field, not only in the panel.
  const help = useProcedure(asked).data?.fields ?? {};
  const manquants = missingFields(drawnSchema, config);
  const illisibles = Object.values(secrets).filter(
    (draft) => problemOfDraft(draft) !== null,
  );
  const memeType = actuel?.type === type;
  const states = memeType ? (actuel?.secrets ?? []) : [];
  // Slots being added to a pooled field (ADR 0089): typed with the rest, sent on Save.
  const [adding, setAdding] = useState<string[]>([]);
  const fields = inSlotOrder([
    ...(choisi?.secret_fields ?? []),
    ...states.map((s) => s.field),
    ...adding,
  ]);
  const hintOf = (field: string): JsonSchema | undefined =>
    Object.hasOwn(help, field) ? { "x-help": help[field] } : undefined;
  return (
    <form
      className="mt-3 space-y-3 border-t border-line pt-3 text-sm"
      onSubmit={(event) => {
        event.preventDefault();
        if (saving) return;
        const kept = Object.fromEntries(
          states
            .filter((s) => s.source === "reference" && s.reference)
            .map((s) => [s.field, s.reference as string]),
        );
        const { secret_values, secret_refs } = bodyOfDrafts(secrets);
        setSaving(true);
        void onSave({
          type,
          config: sent,
          secret_refs: { ...kept, ...secret_refs },
          secret_values,
        }).finally(() => setSaving(false));
      }}
    >
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("project.connectorForm.implementation")}
        </span>
        <Select
          className="w-full"
          value={type}
          onChange={(event) => {
            setType(event.target.value);
            setConfig(proposedConfig(event.target.value, project?.config));
            setOverride(false);
            setSecrets({});
            setAdding([]);
          }}
        >
          {types.map((candidate) => (
            <option key={candidate.type} value={candidate.type}>
              {candidate.display}
            </option>
          ))}
        </Select>
      </label>
      {choisi && (
        // The form lives in the connector card's drawer (S40-06c): the procedure (S39-23) opens in the
        // drawer's own flow, as the MCP catalogue's install does, not as a side panel over it.
        <div
          className="flex flex-wrap items-center gap-2"
          data-testid="connector-procedure"
        >
          <ProcedurePanel
            {...asked}
            autoOpen={!actuel}
            inline
          />
        </div>
      )}
      {inherited && (
        <ProjectRepositories
          repositories={[inherited.repository, ...inherited.others]}
          slug={project?.slug}
          onOverride={() => setOverride(true)}
        />
      )}
      <SchemaForm
        schema={withFieldHelp(drawnSchema, help)}
        value={config}
        onChange={setConfig}
      />
      {fields.length > 0 && (
        <fieldset className="space-y-2">
          <legend className="text-xs text-ink-muted">
            {t("project.connectorForm.secrets")}
          </legend>
          {fields.map((field) => {
            const fieldState = states.find((s) => s.field === field);
            return fieldState ? (
              <SecretField
                key={field}
                field={field}
                state={fieldState}
                hint={hintOf(field)}
                onSave={(draft) => onSecret(field, draft)}
                onClear={() => onClearSecret(field)}
              />
            ) : (
              <SecretField
                key={field}
                field={field}
                hint={hintOf(field)}
                draft={secrets[field] ?? EMPTY_DRAFT}
                onChange={(draft) => setSecrets({ ...secrets, [field]: draft })}
              />
            );
          })}
          {(choisi?.pooled_fields ?? []).map((field) => (
            <AddKey
              key={`add-${field}`}
              field={field}
              taken={fields}
              onAdd={(slot) => setAdding([...adding, slot])}
            />
          ))}
        </fieldset>
      )}
      <div className="flex justify-end">
        <Button
          size="sm"
          tone="primary"
          type="submit"
          disabled={
            saving || !type || manquants.length > 0 || illisibles.length > 0
          }
        >
          {t("project.connectorForm.save")}
        </Button>
      </div>
    </form>
  );
}

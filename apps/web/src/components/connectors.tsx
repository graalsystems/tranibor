// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { InstallOnGitHub } from "@/components/github-repo-field";
import { ConnectorCard } from "@/components/project-settings/connector-card";
import { isReference } from "@/components/secret-field";
import { Button, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { ConnectorDto, ProjectRequirement } from "@/lib/types";

/** The order in which the console shows the capabilities (that of `tranibor_core.dsl.requirements`). */
const ORDRE = [
  "tracker",
  "scm",
  "ci",
  "cd",
  "runtime",
  "gateway",
  "memory",
  "notify",
];

/**
 * The rows to show: what the workflows require, what is already configured, nothing else.
 * An HR project sees neither `scm`, nor `ci`, nor `cd` (ADR 0034); "add a connector" opens the rest.
 */
export function connectorRows(
  requirements: ProjectRequirement[],
  configures: ConnectorDto[],
): string[] {
  const kinds = new Set([
    ...requirements.map((e) => e.capability),
    ...configures.map((c) => c.kind),
  ]);
  return [...kinds].sort((a, b) => {
    const ra = ORDRE.indexOf(a) === -1 ? ORDRE.length : ORDRE.indexOf(a);
    const rb = ORDRE.indexOf(b) === -1 ? ORDRE.length : ORDRE.indexOf(b);
    return ra - rb || a.localeCompare(b);
  });
}

export { isReference as estUneReference };

/** Cards to show first: what a workflow needs and nothing provides (S40-03b). */
export function missingFirst(
  rows: string[],
  byKind: Map<string, ProjectRequirement>,
  configures: ConnectorDto[],
): string[] {
  const manque = (kind: string) =>
    !configures.some((c) => c.kind === kind) &&
    !!byKind.get(kind) &&
    !byKind.get(kind)?.default_type;
  return [...rows.filter(manque), ...rows.filter((kind) => !manque(kind))];
}

export function Connectors({ slug }: { slug: string }) {
  const client = useQueryClient();
  const { t: translate } = useMessages();
  const requirements = useQuery({
    queryKey: ["requirements", slug],
    queryFn: () => api.projectRequirements(slug),
  });
  const connectors = useQuery({
    queryKey: ["connectors", slug],
    queryFn: () => api.connectors(slug),
  });
  const types = useQuery({
    queryKey: ["connector-types"],
    queryFn: () => api.connectorTypes(),
  });
  const executors = useQuery({
    queryKey: ["executors"],
    queryFn: () => api.executors(),
  });
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const [ajout, setAjout] = useState("");
  const [ajoutees, setAjoutees] = useState<string[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  if (requirements.error)
    return <ErrorNote>{String(requirements.error)}</ErrorNote>;
  const actuelDe = (kind: string) =>
    (connectors.data ?? []).find((c) => c.kind === kind);
  const byKind = new Map(
    (requirements.data ?? []).map((e) => [e.capability, e]),
  );
  // A connector added by hand and then saved is a configured one: one row, not two.
  const rows = missingFirst(
    [
      ...new Set([
        ...connectorRows(requirements.data ?? [], connectors.data ?? []),
        ...ajoutees,
      ]),
    ],
    byKind,
    connectors.data ?? [],
  );
  // The runtimes this deployment runs (`GET /platform/executors`): a project cannot pick another one.
  // An empty answer means the deployment did not say, not that nothing runs.
  const permis = new Set<string>(
    (executors.data ?? []).filter((e) => e.enabled).map((e) => e.kind),
  );
  const typesDe = (kind: string) =>
    (types.data ?? []).filter(
      (t) =>
        t.kind === kind &&
        (kind !== "runtime" ||
          permis.size === 0 ||
          permis.has(t.type) ||
          actuelDe(kind)?.type === t.type),
    );
  const others = [...new Set((types.data ?? []).map((t) => t.kind))]
    .filter((k) => !rows.includes(k))
    .sort();

  async function agir(
    action: () => Promise<unknown>,
    succes: string | ((result: unknown) => string),
  ) {
    setErreur(null);
    setMessage(null);
    try {
      const result = await action();
      setMessage(typeof succes === "function" ? succes(result) : succes);
      await client.invalidateQueries({ queryKey: ["connectors", slug] });
      await client.invalidateQueries({ queryKey: ["requirements", slug] });
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : translate("partsA.common.refused"),
      );
    }
  }

  return (
    <div>
      <div className="space-y-3">
        {(message || erreur) && (
          <div>
            {message && (
              <p className="text-sm text-ok" role="status">
                {message}
              </p>
            )}
            {erreur && <ErrorNote>{erreur}</ErrorNote>}
            {erreur && /GitHub App is not installed/.test(erreur) && (
              <div className="mt-2">
                <InstallOnGitHub />
              </div>
            )}
          </div>
        )}
        <ul
          className="grid gap-3 md:grid-cols-2 xl:grid-cols-3"
          data-testid="connectors"
        >
          {rows.map((kind) => (
            <ConnectorCard
              key={kind}
              kind={kind}
              exigence={byKind.get(kind)}
              actuel={(connectors.data ?? []).find((c) => c.kind === kind)}
              types={typesDe(kind)}
              project={
                project.data && {
                  id: project.data.id,
                  slug,
                  config: project.data.config,
                }
              }
              onSave={(body) =>
                agir(
                  () => api.putConnector(slug, kind, body),
                  (saved) => {
                    const { status, last_error } = saved as ConnectorDto;
                    if (status === "ok")
                      return translate("partsA.connectors.savedConnected", {
                        kind,
                      });
                    if (status === "error")
                      return translate("partsA.connectors.savedFailing", {
                        kind,
                        error:
                          last_error ??
                          translate("partsA.connectors.testFailed"),
                      });
                    return translate("partsA.connectors.savedUntested", {
                      kind,
                    });
                  },
                )
              }
              onSecret={(field, draft) =>
                agir(
                  async () => {
                    if (draft.mode === "value")
                      await api.setConnectorSecret(
                        slug,
                        kind,
                        field,
                        draft.text,
                      );
                    else {
                      const refs = {
                        ...(actuelDe(kind)?.secret_refs ?? {}),
                        [field]: draft.text,
                      };
                      await api.putConnector(slug, kind, {
                        type: actuelDe(kind)?.type,
                        config: actuelDe(kind)?.config ?? {},
                        secret_refs: refs,
                      });
                    }
                  },
                  translate("partsA.connectors.secretSaved", {
                    kind,
                    field: field.replaceAll("_", " "),
                  }),
                )
              }
              onClearSecret={(field) =>
                agir(
                  () => api.clearConnectorSecret(slug, kind, field),
                  translate("partsA.connectors.secretCleared", {
                    kind,
                    field: field.replaceAll("_", " "),
                  }),
                )
              }
              onTest={() =>
                agir(
                  async () => {
                    const outcome = await api.testConnector(slug, kind);
                    if (!outcome.ok) {
                      throw new Error(
                        `${kind}: ` +
                          outcome.checks
                            .map(
                              (c) =>
                                `${c.name} ${c.ok ? "✓" : `✗ ${c.detail ?? ""}`}`,
                            )
                            .join(", "),
                      );
                    }
                  },
                  translate("partsA.connectors.connectionOk", { kind }),
                )
              }
            />
          ))}
        </ul>
        {others.length > 0 && (
          <form
            className="flex items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (ajout) setAjoutees([...ajoutees, ajout]);
              setAjout("");
            }}
          >
            <label className="space-y-1">
              <span className="text-xs text-ink-muted">
                {translate("partsA.connectors.addConnector")}
              </span>
              <Select
                className="w-auto"
                value={ajout}
                onChange={(event) => setAjout(event.target.value)}
              >
                <option value="">—</option>
                {others.map((kind) => (
                  <option key={kind} value={kind}>
                    {kind}
                  </option>
                ))}
              </Select>
            </label>
            <Button size="sm" type="submit" disabled={!ajout}>
              {translate("partsA.common.add")}
            </Button>
          </form>
        )}
      </div>
    </div>
  );
}

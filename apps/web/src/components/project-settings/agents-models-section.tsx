// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { EvalMatrixTable } from "@/components/eval-matrix";
import { ModelRefusal, useModelVerdict } from "@/components/model-refusal";
import { modelHref } from "@/lib/library-models";
import { Combobox, type ComboboxOption } from "@/components/pickers/combobox";
import {
  SettingsSection,
  useSectionWrites,
} from "@/components/project-settings/section";
import {
  Button,
  Card,
  Disclosure,
  Empty,
  ErrorNote,
  ReadState,
  Field,
  Select,
} from "@/components/ui";
import { api } from "@/lib/api";
import {
  useProjectConfigPatch,
  type ProjectConfigValue,
} from "@/lib/project-config";
import { useSession } from "@/lib/session";
import { usableModels } from "@/lib/usable-models";
import type { AgentBackendInfo, ProjectDto, ProjectModels } from "@/lib/types";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

const PROFILES = ["standard", "strong", "cheap", "by_size"];

/** The models the project's agents call, and the combinations the nightly evals have validated. */
export function AgentsModelsSection({ slug }: { slug: string }) {
  const { org } = useSession();
  const verdict = useModelVerdict(org);
  const { t } = useMessages();
  const matrix = useQuery({
    queryKey: ["matrix", slug],
    queryFn: () => api.modelMatrix(slug),
  });
  const models = useQuery({
    queryKey: ["models", slug],
    queryFn: () => api.models(slug),
  });
  // The models the organisation lets agents use (`/admin/models`, ADR 0060), the gateway's list when it has none.
  const platformModels = useQuery({
    queryKey: ["usable-models", org, slug, null],
    // Asked for this project: each model says whether the data policy admits it for what the project's agents
    // can reach (ADR 0351, S106-20), the floor of the project when no agent is named.
    queryFn: () => usableModels(org, { usage: "agent", project: slug }),
  });
  const { faire, notice } = useSectionWrites(slug);
  return (
    <SettingsSection
      id="agents-models"
      title={t("project.agentsModels.title")}
      lead={t("project.agentsModels.lead")}
    >
      {notice}
      <BackendCard slug={slug} />
      <Card title={t("project.agentsModels.profilesCard")}>
        <ModelsEditor
          models={models.data}
          disponibles={(platformModels.data ?? []).map((m): ModelOption => {
            const what = verdict(m);
            return {
              value: m.model_name,
              label:
                what === "refuse"
                  ? `${m.model_name}${t("agents.model.notAllowedSuffix")}`
                  : m.model_name,
              detail:
                m.display_name && m.display_name !== m.model_name
                  ? m.display_name
                  : undefined,
              // `enforce`: listed, read, never chosen (a disabled option). `report`: still chosen, with a soft
              // note. `off`: nothing at all.
              ...(what === "ok"
                ? {}
                : {
                    disabled: what === "refuse",
                    soft: what === "would-refuse",
                    refusal: m.refusal ?? undefined,
                    note:
                      what === "refuse"
                        ? (m.refusal ?? undefined)
                        : [t("agents.model.wouldBeRefused"), m.refusal]
                            .filter(Boolean)
                            .join(" "),
                    link: {
                      href: modelHref(m.model_name),
                      label: t("agents.model.seeUse"),
                    },
                  }),
            };
          })}
          onSave={(body) =>
            faire(
              () => api.putModels(slug, body),
              t("project.agentsModels.profilesSaved"),
              ["models", "matrix"],
            )
          }
        />
      </Card>
      <Disclosure
        title={t("project.agentsModels.evaluated")}
        summary={t("project.agentsModels.publishedCount", {
          count: (matrix.data?.entries ?? []).length,
        })}
      >
        <div className="space-y-2 p-4 pt-0">
          <p className="text-sm text-ink-muted">
            {t("project.agentsModels.published")}
          </p>
          <EvalMatrixTable entries={matrix.data?.entries ?? []} />
          <ReadState
            lecture={matrix}
            quoi={t("project.agentsModels.readMatrix")}
          />
          {matrix.data && (matrix.data.entries ?? []).length === 0 && (
            <Empty>{t("project.agentsModels.noEval")}</Empty>
          )}
        </div>
      </Disclosure>
    </SettingsSection>
  );
}

/** A model of the list: the combobox's option, with the API's sentence and whether its note is only a remark. */
type ModelOption = ComboboxOption & { refusal?: string; soft?: boolean };

export function ModelsEditor({
  models,
  disponibles,
  onSave,
}: {
  models?: ProjectModels;
  disponibles: ModelOption[];
  onSave: (body: ProjectModels) => Promise<void>;
}) {
  const { t } = useMessages();
  const [profils, setProfils] = useState<Record<string, string>>({});
  const [seeded, setSeeded] = useState<ProjectModels | null>(null);
  const [allowUnvalidated, setAllowUnvalidated] = useState(false);
  if (models && models !== seeded) {
    setSeeded(models);
    setProfils(
      Object.fromEntries(
        Object.entries(models.profiles ?? {}).map(([k, v]) => [
          k,
          v.litellm_model,
        ]),
      ),
    );
    setAllowUnvalidated(models.allow_unvalidated ?? false);
  }
  // A model the project already names stays offered even when the catalogue no longer lists it.
  const options: ModelOption[] = [
    ...disponibles,
    ...Object.values(profils)
      .filter((m) => m && !disponibles.some((o) => o.value === m))
      .map((m) => ({ value: m, label: m })),
  ];
  const forbiddenNow = (profil: string) =>
    options.find((o) => o.value === profils[profil] && (o.disabled || o.soft));
  return (
    <div className="space-y-2 text-sm">
      {PROFILES.map((profil) => (
        <div key={profil} className="space-y-1">
        <div className="flex items-center justify-between gap-3">
          <span className="font-mono text-xs">profile:{profil}</span>
          {/* A combobox, not an <input list>: a datalist only offers what starts with the value already there. */}
          <Combobox
            free
            aria-label={`profile:${profil}`}
            aria-describedby={
              forbiddenNow(profil) ? `refusal-${profil}` : undefined
            }
            aria-invalid={forbiddenNow(profil)?.disabled ? true : undefined}
            value={profils[profil] ?? ""}
            options={options}
            placeholder={
              models?.inherited?.[profil]
                ? t("project.agentsModels.inherited", {
                    model: models.inherited[profil],
                  })
                : "platform/standard"
            }
            onChange={(model) =>
              setProfils((p) => ({ ...p, [profil]: model }))
            }
            className="w-64 font-mono"
          />
        </div>
        {forbiddenNow(profil) && (
          // The profile's model is no longer admitted for this project's data: kept as it is, with a warning.
          <ModelRefusal
            id={`refusal-${profil}`}
            current
            soft={forbiddenNow(profil)!.soft}
            model={profils[profil]!}
            refusal={forbiddenNow(profil)!.refusal ?? forbiddenNow(profil)!.note}
          />
        )}
        </div>
      ))}
      <label className="flex items-center gap-2 text-xs text-ink-muted">
        <input
          type="checkbox"
          checked={allowUnvalidated}
          onChange={(e) => setAllowUnvalidated(e.target.checked)}
        />
        {t("project.agentsModels.allowUnvalidated")}
      </label>
      <div className="flex justify-end">
        <Button
          tone="primary"
          onClick={() =>
            void onSave({
              profiles: Object.fromEntries(
                Object.entries(profils)
                  .filter(([, v]) => v)
                  .map(([k, v]) => [
                    k,
                    { litellm_model: v, params: {}, max_turns_factor: 1 },
                  ]),
              ),
              allow_unvalidated: allowUnvalidated,
              inherited: {},
            })
          }
        >
          {t("project.agentsModels.saveProfiles")}
        </Button>
      </div>
    </div>
  );
}

/** The backends this deployment runs: a project picks its default among them, never outside them. */
export function usableBackends(backends: AgentBackendInfo[]): string[] {
  return backends.filter((b) => b.enabled).map((b) => b.name);
}

/** Why a default/allowed pair cannot be saved, or null. */
export function backendProblem(
  defaultBackend: string,
  allowed: string[],
  t: Translate = english,
): string | null {
  if (allowed.length > 0 && !allowed.includes(defaultBackend))
    return t("project.agentsModels.backendProblem");
  return null;
}

function BackendCard({ slug }: { slug: string }) {
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const backends = useQuery({
    queryKey: ["backends"],
    queryFn: () => api.backends(),
  });
  // Above the form a save re-seeds, so that its "saved" line survives the remount.
  const saving = useProjectConfigPatch(slug);
  if (!project.data) return null;
  return (
    <BackendForm
      saving={saving}
      key={JSON.stringify(
        (project.data.config as ProjectConfigValue).agent ?? {},
      )}
      project={project.data}
      backends={backends.data ?? []}
      loading={backends.isLoading}
      failed={backends.error ? String(backends.error) : null}
    />
  );
}

function BackendForm({
  project,
  backends,
  loading,
  failed,
  saving,
}: {
  project: ProjectDto;
  backends: AgentBackendInfo[];
  loading: boolean;
  failed: string | null;
  saving: ReturnType<typeof useProjectConfigPatch>;
}) {
  const { t } = useMessages();
  const agent = (project.config as ProjectConfigValue).agent ?? {};
  const { patch, pending, message, error } = saving;
  const [defaultBackend, setDefaultBackend] = useState(
    agent.default_backend ?? "claude-code",
  );
  const [allowed, setAllowed] = useState<string[]>(
    agent.allowed_backends ?? [],
  );
  const usable = usableBackends(backends);
  const options = Array.from(new Set([...usable, defaultBackend]));
  const problem = backendProblem(defaultBackend, allowed, t);
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void patch(
          (latest) => ({
            agent: {
              ...latest.agent,
              default_backend: defaultBackend,
              allowed_backends: allowed,
            },
          }),
          {
            saved: t("project.agentsModels.backendSaved"),
          },
        );
      }}
    >
      <Card title={t("project.agentsModels.backendCard")}>
        <div className="grid gap-3 md:grid-cols-2">
          <Field
            label={t("project.agentsModels.defaultBackend")}
            hint={t("project.agentsModels.defaultBackendHint")}
          >
            {(p) => (
              <Select
                {...p}
                value={defaultBackend}
                onChange={(e) => setDefaultBackend(e.target.value)}
              >
                {options.map((name) => (
                  <option key={name} value={name}>
                    {name}
                    {usable.includes(name) || loading
                      ? ""
                      : t("project.agentsModels.notRun")}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <fieldset className="space-y-1">
            <legend className="text-xs text-ink-muted">
              {t("project.agentsModels.allowed")}
            </legend>
            {usable.map((name) => (
              <label key={name} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={allowed.includes(name)}
                  onChange={(e) =>
                    setAllowed(
                      e.target.checked
                        ? [...allowed, name]
                        : allowed.filter((n) => n !== name),
                    )
                  }
                />
                {name}
              </label>
            ))}
          </fieldset>
        </div>
        {failed && <ErrorNote>{failed}</ErrorNote>}
        {problem && <p className="mt-2 text-xs text-danger-text">{problem}</p>}
        <div className="mt-3 flex flex-wrap items-center justify-end gap-3">
          {message && (
            <p className="text-sm text-ok" role="status">
              {message}
            </p>
          )}
          {error && <ErrorNote>{error}</ErrorNote>}
          <Button
            tone="primary"
            type="submit"
            disabled={pending || problem !== null}
          >
            {t("project.agentsModels.saveBackend")}
          </Button>
        </div>
      </Card>
    </form>
  );
}

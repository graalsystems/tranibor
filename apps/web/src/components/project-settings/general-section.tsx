// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ProjectDataClass } from "@/components/project-settings/data-class-card";
import { SettingsSection } from "@/components/project-settings/section";
import { Button, Card, ErrorNote, Field, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import {
  useProjectConfigPatch,
  type ProjectConfigValue,
} from "@/lib/project-config";
import { nameOfUrl } from "@/lib/repositories";
import type { ProjectDto, TemplateSummary } from "@/lib/types";
import { rich } from "@/components/project/rich";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";
import { projectStatusWord } from "@/lib/statuses";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

const LANGUAGES = [
  "python",
  "node",
  "go",
  "java",
  "dotnet",
  "rust",
  "other",
] as const;
type Language = (typeof LANGUAGES)[number];
type Row = { key: string; value: string };

/** `1.2.3` against `1.10.0`, numerically. */
function newerThan(a: string, b: string): boolean {
  const [x, y] = [a, b].map((v) =>
    v.split(".").map((n) => Number.parseInt(n, 10) || 0),
  );
  for (let i = 0; i < 3; i += 1)
    if ((x?.[i] ?? 0) !== (y?.[i] ?? 0)) return (x?.[i] ?? 0) > (y?.[i] ?? 0);
  return false;
}

/** The version of the project's template the manifest now offers, when it is newer than the one in use. */
export function newerTemplateVersion(
  templateRef: string | null | undefined,
  templates: TemplateSummary[],
): string | null {
  const [name, version] = (templateRef ?? "").split("@");
  if (!name || !version) return null;
  const offered = templates.filter(
    (t) => t.name === name && t.is_published && newerThan(t.version, version),
  );
  return (
    offered.sort((a, b) => (newerThan(a.version, b.version) ? -1 : 1))[0]
      ?.version ?? null
  );
}

const toRows = (record: Record<string, string> | undefined): Row[] =>
  Object.entries(record ?? {}).map(([key, value]) => ({ key, value }));
const fromRows = (rows: Row[]): Record<string, string> =>
  Object.fromEntries(
    rows.filter((r) => r.key.trim()).map((r) => [r.key.trim(), r.value]),
  );
const blank = (value: string): string | undefined =>
  value.trim() === "" ? undefined : value.trim();

/**
 * The Git LFS files the runner fetches for a step (#3254): path patterns separated by commas, `*` for
 * every one; none, and the LFS files stay pointers. Duplicates are dropped.
 */
export function lfsPatterns(value: string): string[] | undefined {
  const patterns = [
    ...new Set(
      value
        .split(",")
        .map((p) => p.trim())
        .filter(Boolean),
    ),
  ];
  return patterns.length > 0 ? patterns : undefined;
}

/** The software-delivery section of the configuration (ADR 0181 C2): the repositories and the GitOps. */
type Delivery = NonNullable<ProjectConfigValue["delivery"]>;
type NamedRepository = NonNullable<Delivery["repositories"]>[number];

/**
 * The latest `delivery` section with the primary and the other repositories the form holds; what the
 * form does not edit (the GitOps) is kept. `undefined` when nothing is left: a project without a repository.
 */
function deliveryWith(
  latest: Delivery | null | undefined,
  own: Pick<Delivery, "repo" | "repositories">,
): Delivery | undefined {
  const section: Record<string, unknown> = { ...latest, ...own };
  for (const [key, value] of Object.entries(section))
    if (value === undefined || value === null) delete section[key];
  return Object.keys(section).length > 0 ? (section as Delivery) : undefined;
}
/** Another repository of the project (ADR 0124), as the card edits it; the fields it does not show are kept. */
type RepoRow = {
  name: string;
  url: string;
  branch: string;
  test: string;
  lint: string;
  typecheck: string;
  rest: Partial<NamedRepository>;
};
const SLUG = /^[a-z0-9][a-z0-9-]{0,62}$/;

const toRepoRows = (list: NamedRepository[] | undefined): RepoRow[] =>
  (list ?? []).map((r) => ({
    name: r.name,
    url: r.url,
    branch: r.default_branch ?? "main",
    test: r.test_command ?? "",
    lint: r.lint_command ?? "",
    typecheck: r.typecheck_command ?? "",
    rest: r,
  }));
const fromRepoRows = (rows: RepoRow[]): NamedRepository[] =>
  rows.map((r) => ({
    ...r.rest,
    name: r.name.trim(),
    url: r.url.trim(),
    default_branch: blank(r.branch) ?? "main",
    test_command: blank(r.test),
    lint_command: blank(r.lint),
    typecheck_command: blank(r.typecheck),
  }));

/** Why the repositories cannot be saved as they are, or `null`: the API refuses the same. */
export function repositoriesProblem(
  primary: string | null,
  rows: RepoRow[],
  t: Translate = english,
): string | null {
  if (rows.length === 0) return null;
  if (primary === null) return t("project.general.needPrimary");
  if (rows.some((r) => !r.url.trim())) return t("project.general.needUrl");
  if (rows.some((r) => !SLUG.test(r.name.trim())))
    return t("project.general.needName");
  const names = [primary, ...rows.map((r) => r.name.trim())];
  const twice = names.find((name, index) => names.indexOf(name) !== index);
  return twice ? t("project.general.twice", { name: twice }) : null;
}

/** The project's name, repository, measured checks, environments, labels and definition-of-done facts. */
export function GeneralSection({ slug }: { slug: string }) {
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const templates = useQuery({
    queryKey: ["templates"],
    queryFn: () => api.templates(),
  });
  const { t } = useMessages();
  // Held here, above the form the save re-seeds: the form remounts with the saved data, and its
  // "saved" line must survive it.
  const saving = useProjectConfigPatch(slug);
  return (
    <SettingsSection
      id="general"
      title={t("project.general.title")}
      lead={t("project.general.lead")}
    >
      {project.error && <ErrorNote>{String(project.error)}</ErrorNote>}
      {project.data && <ProjectActivation project={project.data} slug={slug} />}
      {project.data && (
        <ProjectDataClass
          key={String((project.data.config as ProjectConfigValue).data_class ?? "")}
          slug={slug}
          config={project.data.config as ProjectConfigValue}
        />
      )}
      {project.data && (
        // Re-seeded from the server after each save, never while a person is typing.
        <GeneralForm
          key={`${project.data.name}|${JSON.stringify(project.data.config)}`}
          project={project.data}
          templates={templates.data ?? []}
          saving={saving}
        />
      )}
    </SettingsSection>
  );
}

/** What the button does for a project that is not active: none when there is nothing to do here. */
export function activationGesture(
  project: Pick<ProjectDto, "status" | "template_ref" | "config">,
  t: Translate = english,
): string | null {
  const key = activationKey(project);
  return key === null ? null : t(key);
}

/** The gesture's catalogue key (ADR 0241): the button's words, and whether it provisions. */
function activationKey(
  project: Pick<ProjectDto, "status" | "template_ref" | "config">,
): MessageKey | null {
  const status = project.status;
  if (status === "active" || status === "archived") return null;
  if (status === "provisioning") return "project.general.gestureProvisioning";
  if (status === "suspended") return "project.general.gestureResume";
  const repo = (project.config as ProjectConfigValue | undefined)?.delivery
    ?.repo?.url;
  // Without a template or a repository, there is nothing to provision: the API activates it at once.
  return project.template_ref || repo
    ? "project.general.gestureProvision"
    : "project.general.gestureActivate";
}

/** A project that is not active runs nothing; this is where it becomes active. */
function ProjectActivation({
  project,
  slug,
}: {
  project: ProjectDto;
  slug: string;
}) {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { t } = useMessages();
  const gesture = activationKey(project);
  if (gesture === null) return null;
  async function activate() {
    setBusy(true);
    setError(null);
    try {
      await api.provision(slug);
      await Promise.all([
        client.invalidateQueries({ queryKey: ["project", slug] }),
        client.invalidateQueries({ queryKey: ["readiness", slug] }),
        client.invalidateQueries({ queryKey: ["provision", slug] }),
      ]);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("project.general.refused"),
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card title={t("project.general.status")}>
      <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
        <p className="min-w-0 flex-1" data-testid="project-status">
          {rich(t("project.general.statusLine"), {
            status: <strong>{projectStatusWord(project.status, t)}</strong>,
          })}
          {gesture === "project.general.gestureProvision" &&
            t("project.general.provisionExplained")}
        </p>
        <Button
          tone="accent"
          onClick={() => void activate()}
          disabled={busy || project.status === "provisioning"}
        >
          {t(gesture)}
        </Button>
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
    </Card>
  );
}

function GeneralForm({
  project,
  templates,
  saving,
}: {
  project: ProjectDto;
  templates: TemplateSummary[];
  saving: ReturnType<typeof useProjectConfigPatch>;
}) {
  const config = project.config as ProjectConfigValue;
  const { t } = useMessages();
  const { patch, pending, message, error } = saving;
  const [name, setName] = useState(project.name);
  const [envs, setEnvs] = useState<string[]>(config.envs ?? []);
  const [newEnv, setNewEnv] = useState("");
  const [labels, setLabels] = useState<Row[]>(toRows(config.labels));
  const primaryRepo = config.delivery?.repo;
  const [url, setUrl] = useState(primaryRepo?.url ?? "");
  const [branch, setBranch] = useState(primaryRepo?.default_branch ?? "main");
  const [language, setLanguage] = useState<string>(primaryRepo?.language ?? "");
  const [prefix, setPrefix] = useState(primaryRepo?.branch_prefix ?? "");
  const [depth, setDepth] = useState(
    primaryRepo?.clone_depth ? String(primaryRepo.clone_depth) : "",
  );
  const [lfs, setLfs] = useState((primaryRepo?.lfs_fetch ?? []).join(", "));
  const [testCommand, setTestCommand] = useState(
    primaryRepo?.test_command ?? "",
  );
  const [lintCommand, setLintCommand] = useState(
    primaryRepo?.lint_command ?? "",
  );
  const [typecheckCommand, setTypecheckCommand] = useState(
    primaryRepo?.typecheck_command ?? "",
  );
  const [repoName, setRepoName] = useState(primaryRepo?.name ?? "");
  const [others, setOthers] = useState<RepoRow[]>(
    toRepoRows(config.delivery?.repositories),
  );
  const [facts, setFacts] = useState<Row[]>(toRows(config.dod?.facts));
  const newer = newerTemplateVersion(
    project.template_ref ?? config.template_ref,
    templates,
  );
  const hasRepo = url.trim() !== "";
  const checksWithoutRepo =
    !hasRepo &&
    [testCommand, lintCommand, typecheckCommand].some((c) => c.trim());
  const primary = hasRepo ? (blank(repoName) ?? nameOfUrl(url)) : null;
  const othersProblem = repositoriesProblem(primary, others, t);

  /**
   * The other repository at `index` becomes the primary, and the primary takes its place in the list.
   * Never a read-only one (`access: read`, ADR 0275 §4): the primary is always written to, and the swap
   * would drop its access and make it writable without anybody saying so.
   */
  function makePrimary(index: number) {
    const row = others[index];
    if (!row || primary === null || row.rest.access === "read") return;
    const former: RepoRow = {
      name: primary,
      url,
      branch,
      test: testCommand,
      lint: lintCommand,
      typecheck: typecheckCommand,
      rest: {
        language: (blank(language) as Language | undefined) ?? undefined,
        branch_prefix: blank(prefix),
        clone_depth: depth.trim() ? Number.parseInt(depth, 10) : undefined,
        lfs_fetch: lfsPatterns(lfs),
      },
    };
    setOthers(others.map((r, i) => (i === index ? former : r)));
    setRepoName(row.name);
    setUrl(row.url);
    setBranch(row.branch);
    setTestCommand(row.test);
    setLintCommand(row.lint);
    setTypecheckCommand(row.typecheck);
    setLanguage(row.rest.language ?? "");
    setPrefix(row.rest.branch_prefix ?? "");
    setDepth(row.rest.clone_depth ? String(row.rest.clone_depth) : "");
    setLfs((row.rest.lfs_fetch ?? []).join(", "));
  }

  function addEnv() {
    const env = newEnv.trim();
    if (env && !envs.includes(env)) setEnvs([...envs, env]);
    setNewEnv("");
  }

  async function save() {
    await patch(
      (latest) => ({
        envs: envs.length > 0 ? envs : undefined,
        labels:
          Object.keys(fromRows(labels)).length > 0
            ? fromRows(labels)
            : undefined,
        delivery: deliveryWith(latest.delivery, {
          repo: hasRepo
            ? {
                ...latest.delivery?.repo,
                name: blank(repoName),
                url: url.trim(),
                default_branch: blank(branch) ?? "main",
                language:
                  (blank(language) as Language | undefined) ?? undefined,
                branch_prefix: blank(prefix),
                clone_depth: depth.trim()
                  ? Number.parseInt(depth, 10)
                  : undefined,
                lfs_fetch: lfsPatterns(lfs),
                test_command: blank(testCommand),
                lint_command: blank(lintCommand),
                typecheck_command: blank(typecheckCommand),
              }
            : undefined,
          repositories: others.length > 0 ? fromRepoRows(others) : undefined,
        }),
        dod:
          Object.keys(fromRows(facts)).length > 0 ||
          Object.keys(latest.dod ?? {}).some((k) => k !== "facts")
            ? { ...latest.dod, facts: fromRows(facts) }
            : undefined,
      }),
      { name: name.trim() || project.name, saved: t("project.general.saved") },
    );
  }

  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <Card title={t("project.general.identity")}>
        <div className="grid gap-3 md:grid-cols-2">
          <Field label={t("project.general.name")}>
            {(p) => (
              <Input
                {...p}
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
            )}
          </Field>
          <div className="space-y-1.5 text-sm">
            <span className="text-xs text-ink-muted">
              {t("project.general.template")}
            </span>
            <p className="font-mono text-xs" data-testid="template-ref">
              {project.template_ref ??
                config.template_ref ??
                t("project.general.none")}
            </p>
            {newer && (
              <p className="text-xs text-warn" data-testid="template-newer">
                {t("project.general.newer", { version: newer })}
              </p>
            )}
          </div>
        </div>
        <div className="mt-3 space-y-1.5">
          <span className="text-xs text-ink-muted">
            {t("project.general.environments")}
          </span>
          <ul
            className="flex flex-wrap gap-2"
            aria-label={t("project.general.environments")}
          >
            {envs.map((env) => (
              <li
                key={env}
                className="inline-flex items-center gap-1 rounded-pill border border-line px-2.5 py-0.5 text-xs"
              >
                {env}
                <button
                  type="button"
                  aria-label={t("project.general.removeEnv", { env })}
                  onClick={() => setEnvs(envs.filter((e) => e !== env))}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
          <div className="flex gap-2">
            <Input
              aria-label={t("project.general.newEnv")}
              value={newEnv}
              placeholder="staging"
              className="max-w-48"
              onChange={(e) => setNewEnv(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addEnv();
                }
              }}
            />
            <Button size="sm" onClick={addEnv}>
              {t("project.general.addEnv")}
            </Button>
          </div>
        </div>
        <RowsEditor
          title={t("project.general.labels")}
          keyLabel={t("project.general.label")}
          valueLabel={t("project.general.value")}
          rows={labels}
          onChange={setLabels}
        />
      </Card>

      <Card title={t("project.general.repository")}>
        <div className="grid gap-3 md:grid-cols-2">
          <Field
            label={t("project.general.repoUrl")}
            hint={t("project.general.repoUrlHint")}
          >
            {(p) => (
              <Input
                {...p}
                value={url}
                placeholder="https://github.com/owner/repo.git"
                onChange={(e) => setUrl(e.target.value)}
              />
            )}
          </Field>
          <Field label={t("project.general.defaultBranch")}>
            {(p) => (
              <Input
                {...p}
                value={branch}
                disabled={!hasRepo}
                onChange={(e) => setBranch(e.target.value)}
              />
            )}
          </Field>
          <Field label={t("project.general.language")}>
            {(p) => (
              <Select
                {...p}
                value={language}
                disabled={!hasRepo}
                onChange={(e) => setLanguage(e.target.value)}
              >
                <option value="">—</option>
                {LANGUAGES.map((l) => (
                  <option key={l} value={l}>
                    {l}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field
            label={t("project.general.branchPrefix")}
            hint={t("project.general.branchPrefixHint")}
          >
            {(p) => (
              <Input
                {...p}
                value={prefix}
                disabled={!hasRepo}
                onChange={(e) => setPrefix(e.target.value)}
              />
            )}
          </Field>
          <Field
            label={t("project.general.cloneDepth")}
            hint={t("project.general.cloneDepthHint")}
          >
            {(p) => (
              <Input
                {...p}
                type="number"
                min={1}
                value={depth}
                disabled={!hasRepo}
                onChange={(e) => setDepth(e.target.value)}
              />
            )}
          </Field>
          <Field
            label={t("project.general.lfsFetch")}
            hint={t("project.general.lfsFetchHint")}
          >
            {(p) => (
              <Input
                {...p}
                value={lfs}
                placeholder="assets/**, *.onnx"
                disabled={!hasRepo}
                onChange={(e) => setLfs(e.target.value)}
              />
            )}
          </Field>
          <Field
            label={t("project.general.nameInProject")}
            hint={t("project.general.nameInProjectHint", {
              name: hasRepo ? nameOfUrl(url) : t("project.general.lastSegment"),
            })}
          >
            {(p) => (
              <Input
                {...p}
                value={repoName}
                disabled={!hasRepo}
                placeholder={hasRepo ? nameOfUrl(url) : ""}
                onChange={(e) => setRepoName(e.target.value)}
              />
            )}
          </Field>
        </div>
      </Card>

      <Card title={t("project.general.others")}>
        <p className="mb-3 text-xs text-ink-muted">
          {rich(t("project.general.othersLead"), {
            field: <code>repository</code>,
          })}
        </p>
        <ul className="space-y-3" aria-label={t("project.general.others")}>
          {others.map((row, index) => {
            const set = (change: Partial<RepoRow>) =>
              setOthers(
                others.map((r, i) => (i === index ? { ...r, ...change } : r)),
              );
            return (
              <li
                key={index}
                className="space-y-2 rounded-md border border-line p-3"
              >
                <div className="grid gap-2 md:grid-cols-3">
                  <Input
                    aria-label={t("project.general.repoName", { n: index + 1 })}
                    value={row.name}
                    placeholder="diamctl"
                    onChange={(e) => set({ name: e.target.value })}
                  />
                  <Input
                    aria-label={t("project.general.repoUrlN", { n: index + 1 })}
                    value={row.url}
                    className="md:col-span-2"
                    placeholder="https://github.com/owner/repo.git"
                    onChange={(e) => set({ url: e.target.value })}
                  />
                  <Input
                    aria-label={t("project.general.defaultBranchN", {
                      n: index + 1,
                    })}
                    value={row.branch}
                    onChange={(e) => set({ branch: e.target.value })}
                  />
                  <Input
                    aria-label={t("project.general.testCommandN", {
                      n: index + 1,
                    })}
                    value={row.test}
                    placeholder={t("project.general.testPlaceholder")}
                    onChange={(e) => set({ test: e.target.value })}
                  />
                  <Input
                    aria-label={t("project.general.lintCommandN", {
                      n: index + 1,
                    })}
                    value={row.lint}
                    placeholder={t("project.general.lintPlaceholder")}
                    onChange={(e) => set({ lint: e.target.value })}
                  />
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    aria-label={t("project.general.makePrimaryLabel", {
                      name:
                        row.name ||
                        t("project.general.repositoryN", { n: index + 1 }),
                    })}
                    onClick={() => makePrimary(index)}
                    disabled={primary === null || row.rest.access === "read"}
                    title={
                      row.rest.access === "read"
                        ? t("project.general.makePrimaryReadOnly")
                        : undefined
                    }
                  >
                    {t("project.general.makePrimary")}
                  </Button>
                  <Button
                    size="sm"
                    aria-label={t("project.general.removeLabel", {
                      name:
                        row.name ||
                        t("project.general.repositoryN", { n: index + 1 }),
                    })}
                    onClick={() =>
                      setOthers(others.filter((_, i) => i !== index))
                    }
                  >
                    {t("project.general.remove")}
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
        <div className="mt-3">
          <Button
            size="sm"
            onClick={() =>
              setOthers([
                ...others,
                {
                  name: "",
                  url: "",
                  branch: "main",
                  test: "",
                  lint: "",
                  typecheck: "",
                  rest: {},
                },
              ])
            }
          >
            {t("project.general.addRepository")}
          </Button>
        </div>
        {othersProblem && (
          <p className="mt-2 text-xs text-warn">{othersProblem}</p>
        )}
      </Card>

      <Card title={t("project.general.checks")}>
        <p className="mb-3 text-xs text-ink-muted">
          {t("project.general.checksLead")}
        </p>
        <div className="grid gap-3 md:grid-cols-3">
          <Field label={t("project.general.testCommand")}>
            {(p) => (
              <Input
                {...p}
                value={testCommand}
                disabled={!hasRepo}
                placeholder="pytest -q"
                onChange={(e) => setTestCommand(e.target.value)}
              />
            )}
          </Field>
          <Field label={t("project.general.lintCommand")}>
            {(p) => (
              <Input
                {...p}
                value={lintCommand}
                disabled={!hasRepo}
                placeholder="ruff check ."
                onChange={(e) => setLintCommand(e.target.value)}
              />
            )}
          </Field>
          <Field label={t("project.general.typecheckCommand")}>
            {(p) => (
              <Input
                {...p}
                value={typecheckCommand}
                disabled={!hasRepo}
                placeholder="mypy ."
                onChange={(e) => setTypecheckCommand(e.target.value)}
              />
            )}
          </Field>
        </div>
        {checksWithoutRepo && (
          <p className="mt-2 text-xs text-warn">
            {t("project.general.checksWithoutRepo")}
          </p>
        )}
        <RowsEditor
          title={t("project.general.facts")}
          hint={t("project.general.factsHint")}
          keyLabel={t("project.general.fact")}
          valueLabel={t("project.general.command")}
          rows={facts}
          onChange={setFacts}
        />
      </Card>

      <div className="flex flex-wrap items-center justify-end gap-3">
        {message && (
          <p className="text-sm text-ok" role="status">
            {message}
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
        <Button
          tone="primary"
          type="submit"
          disabled={pending || checksWithoutRepo || othersProblem !== null}
        >
          {t("project.general.save")}
        </Button>
      </div>
    </form>
  );
}

function RowsEditor({
  title,
  hint,
  keyLabel,
  valueLabel,
  rows,
  onChange,
}: {
  title: string;
  hint?: string;
  keyLabel: string;
  valueLabel: string;
  rows: Row[];
  onChange: (rows: Row[]) => void;
}) {
  const { t } = useMessages();
  return (
    <fieldset className="mt-3 space-y-2">
      <legend className="text-xs text-ink-muted">{title}</legend>
      {hint && <p className="text-xs text-ink-muted">{hint}</p>}
      {rows.map((row, index) => (
        <div key={index} className="flex flex-wrap items-center gap-2">
          <Input
            aria-label={t("project.general.rowLabel", {
              label: keyLabel,
              n: index + 1,
            })}
            value={row.key}
            className="w-40"
            onChange={(e) =>
              onChange(
                rows.map((r, i) =>
                  i === index ? { ...r, key: e.target.value } : r,
                ),
              )
            }
          />
          <Input
            aria-label={t("project.general.rowLabel", {
              label: valueLabel,
              n: index + 1,
            })}
            value={row.value}
            className="min-w-0 flex-1 font-mono"
            onChange={(e) =>
              onChange(
                rows.map((r, i) =>
                  i === index ? { ...r, value: e.target.value } : r,
                ),
              )
            }
          />
          <Button
            size="sm"
            onClick={() => onChange(rows.filter((_, i) => i !== index))}
          >
            {t("project.general.remove")}
          </Button>
        </div>
      ))}
      <Button
        size="sm"
        onClick={() => onChange([...rows, { key: "", value: "" }])}
      >
        {t("project.general.add", { what: keyLabel.toLowerCase() })}
      </Button>
    </fieldset>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { cn } from "@/lib/cn";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  hasInstallationOn,
  ownerOf,
  useGitHubStatus,
} from "@/components/github-repo-field";
import { RepositoryChoice } from "@/components/new-project/repository-choice";
import {
  ConnectorForm,
  type ConnectorBody,
} from "@/components/project-settings/connector-form";
import {
  Button,
  Card,
  ErrorNote,
  Heading,
  Input,
  Select,
  StepNumber,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import {
  githubName,
  type ProjectConfigLike,
} from "@/lib/connector-repository";
import { needsWorkspace } from "@/lib/neutral-names";
import { keepDraft, takeDraft } from "@/lib/new-project-draft";
import {
  looksLikeRepository,
  namedRepositories,
  otherRepositoriesProblem,
  repositoryUrl,
  type RepositoryRow,
} from "@/lib/repositories";
import { useMessages, type MessageKey } from "@/lib/i18n";

const STEPS: MessageKey[] = [
  "shell.newProject.stepTemplate",
  "shell.newProject.stepProject",
  "shell.newProject.stepConnectors",
  "shell.newProject.stepSummary",
];
// Product names stay as written; the internal tracker's label is the console's, translated at render.
const TRACKERS: { value: string; label: string; key?: MessageKey }[] = [
  {
    value: "internal",
    label: "Tranibor (requests are filed here)",
    key: "shell.newProject.trackerInternal",
  },
  { value: "github-issues", label: "GitHub Issues / Projects" },
  { value: "jira", label: "Jira" },
  { value: "gitlab-issues", label: "GitLab" },
  { value: "servicenow", label: "ServiceNow" },
];

/** The GitOps repository's URL; like the others, `owner/repo` names one on GitHub. */
const gitopsUrl = (input: string) =>
  looksLikeRepository(input) ? repositoryUrl(input) : input;

/**
 * Creating a project: template -> project -> connectors -> summary -> provisioning.
 *
 * The repository is OPTIONAL (ADR 0012): a trade without code has none, and the wizard
 * required one anyway. The templates come from the API, not from a hard-coded list;
 * the tracker is chosen here, and "Tranibor" means requests are placed in
 * the tool (`items create`, or the board).
 */
export default function NewProjectPage() {
  const router = useRouter();
  const { org } = useSession();
  const { t } = useMessages();
  const trackerLabel = (tracker: (typeof TRACKERS)[number]) =>
    tracker.key ? t(tracker.key) : tracker.label;
  const templates = useQuery({
    queryKey: ["templates"],
    queryFn: () => api.templates(),
  });
  // Without a template, the project may start from a catalogue workflow (ADR 0111 §7).
  const catalogue = useQuery({
    queryKey: ["workflow-catalogue", org],
    queryFn: () => api.workflowCatalogue(org),
  });
  // The tracker's types, so that an external tracker's settings and secrets are typed here (ADR 0228): saved
  // with an empty configuration, a Jira, GitLab or ServiceNow tracker was refused and the project left half made.
  const connectorTypes = useQuery({
    queryKey: ["connector-types"],
    queryFn: () => api.connectorTypes(),
  });
  const [trackerBody, setTrackerBody] = useState<ConnectorBody | null>(null);
  const [step, setStep] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // What has already been created: a failure in the middle is not replayed from the start (S23-06). Before, the
  // project was created, the tracker refused, and "create" then returned 409 forever.
  const [fait, setFait] = useState<{
    projet: { id: string; slug: string } | null;
    tracker: boolean;
    workflow?: boolean;
  }>({
    projet: null,
    tracker: false,
  });
  // The project's other repositories (ADR 0124), beside the primary asked for below.
  const [others, setOthers] = useState<RepositoryRow[]>([]);
  const [form, setForm] = useState({
    template: "",
    workflow: "",
    slug: "",
    name: "",
    // Asked first, with no default (owner review of 2026-11-03): a code project was assumed, and an
    // onboarding project was asked for a repository, a language and a Slack channel.
    sansDepot: null as boolean | null,
    repo: "",
    language: "python",
    tracker: "internal",
    gitops: "",
    channel: "",
  });

  const draft = { step, form, others };
  const latest = useRef(draft);
  useEffect(() => {
    latest.current = draft;
  });
  useEffect(() => {
    const kept = takeDraft<typeof draft>();
    if (kept) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- read once, at mount, outside server rendering
      setForm(kept.form);
      setOthers(kept.others);
      setStep(kept.step);
    }
    const leaving = () => keepDraft(latest.current);
    window.addEventListener("pagehide", leaving);
    return () => window.removeEventListener("pagehide", leaving);
  }, []);

  function set<K extends keyof typeof form>(key: K, value: (typeof form)[K]) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  const slugValid = /^[a-z0-9][a-z0-9-]{0,62}$/.test(form.slug);
  const primaryValid = looksLikeRepository(form.repo);
  const othersProblem = form.sansDepot
    ? null
    : otherRepositoriesProblem({ url: repositoryUrl(form.repo) }, others);
  const repoValid = form.sansDepot || (primaryValid && othersProblem === null);
  const withTemplate = !form.sansDepot && form.template !== "";
  // The workflow the platform gives a project without a template (ADR 0110): adopting it again is moot.
  const automatique = form.sansDepot
    ? "core/default-request"
    : "core/default-simple";
  const offerts = (catalogue.data ?? []).filter(
    (e) => !form.sansDepot || !needsWorkspace(e),
  );
  const choisi = withTemplate
    ? undefined
    : offerts.find((e) => `${e.source}/${e.name}` === form.workflow);
  const trackerType = (connectorTypes.data ?? []).find(
    (t) => t.kind === "tracker" && t.type === form.tracker,
  );
  const trackerToSet = form.tracker !== "internal" && trackerType !== undefined;

  const github = useGitHubStatus();
  // What the API does with the project's repository: its connector is created with it, or waits for the App.
  const onGitHub =
    !form.sansDepot && primaryValid
      ? githubName(repositoryUrl(form.repo))
      : null;
  const scmComes =
    onGitHub !== null &&
    github.data?.configured === true &&
    hasInstallationOn(github.data, ownerOf(onGitHub));
  const delivery = {
    repo: {
      url: repositoryUrl(form.repo),
      default_branch: "main",
      language: form.language,
    },
    ...(others.length > 0 ? { repositories: namedRepositories(others) } : {}),
    ...(form.gitops
      ? { gitops: { repo_url: gitopsUrl(form.gitops), apps: [form.slug] } }
      : {}),
  };

  async function create() {
    setBusy(true);
    setError(null);
    let project = fait.projet;
    try {
      const config: Record<string, unknown> = { slug: form.slug, org };
      if (!form.sansDepot) {
        // The software-delivery section (ADR 0181 C2): the repository and the GitOps live in it only.
        config.delivery = delivery;
      }
      if (form.channel) config.notify = { slack_channel: form.channel };
      if (!project) {
        const cree = await api.createProject(org, {
          slug: form.slug,
          name: form.name || form.slug,
          template_ref: withTemplate ? form.template : null,
          config,
        });
        project = { id: cree.id, slug: cree.slug };
        setFait({ projet: project, tracker: false });
      }
      if (!fait.tracker) {
        await api.putConnector(
          project.id,
          "tracker",
          trackerBody ?? { type: form.tracker, config: {} },
        );
        setFait({ projet: project, tracker: true });
      }
      if (choisi && form.workflow !== automatique && !fait.workflow) {
        await api.adoptWorkflow(project.id, {
          source: choisi.source,
          name: choisi.name,
          version: choisi.version,
          make_default: true,
        });
        setFait({ projet: project, tracker: true, workflow: true });
      }
      // Without a template, a project with no repository has nothing to provision: the API activates it.
      if (withTemplate || form.sansDepot) await api.provision(project.id);
      router.push(`/p/${project.slug}`);
    } catch (cause) {
      const message =
        cause instanceof Error ? cause.message : t("shell.newProject.refused");
      setError(
        project
          ? t(
              fait.tracker
                ? "shell.newProject.failedProvisioning"
                : "shell.newProject.failedTracker",
              {
                slug: project.slug,
                message,
              },
            )
          : t("shell.newProject.creationRefused", { message }),
      );
      setBusy(false);
    }
  }

  const waitingReason =
    step === 0 && form.sansDepot === null
      ? t("shell.newProject.waitKind")
      : step === 1 && !form.slug
        ? t("shell.newProject.waitSlug")
        : step === 1 && !slugValid
          ? t("shell.newProject.waitSlugInvalid")
          : step === 1 && !repoValid
            ? !primaryValid
              ? form.repo
                ? t("shell.newProject.waitRepoInvalid")
                : t("shell.newProject.waitRepo")
              : t("shell.newProject.waitOtherRepos")
            : step === 2 && trackerToSet && trackerBody === null
              ? t("shell.newProject.waitTracker")
              : null;

  const trackerEntry = TRACKERS.find((x) => x.value === form.tracker);
  const recapitulatif: [string, string][] = [
    [t("shell.common.organisation"), org],
    [
      t("shell.newProject.sumTemplate"),
      form.sansDepot
        ? t("shell.newProject.sumNoRepo")
        : form.template || t("shell.newProject.none"),
    ],
    ...(withTemplate
      ? []
      : ([
          [
            t("shell.common.workflow"),
            choisi
              ? `${choisi.title} (${choisi.source})`
              : t("shell.newProject.automatic"),
          ],
        ] as [string, string][])),
    [t("shell.newProject.sumIdentifier"), form.slug],
    [t("shell.newProject.sumDisplayName"), form.name || form.slug],
    [
      t("shell.newProject.sumRepository"),
      form.sansDepot ? t("shell.newProject.none") : form.repo,
    ],
    ...(form.sansDepot || others.length === 0
      ? []
      : ([
          [
            t("shell.newProject.otherRepositories"),
            namedRepositories(others)
              .map((r) => r.name)
              .join(", "),
          ],
        ] as [string, string][])),
    ...(form.sansDepot
      ? []
      : ([[t("shell.newProject.sumLanguage"), form.language]] as [
          string,
          string,
        ][])),
    ...(form.sansDepot
      ? []
      : ([
          [
            t("shell.newProject.sumScm"),
            scmComes
              ? t("shell.newProject.scmComes")
              : t("shell.newProject.scmLater"),
          ],
        ] as [string, string][])),
    [
      t("shell.newProject.sumTracker"),
      trackerEntry ? trackerLabel(trackerEntry) : form.tracker,
    ],
    ...(form.sansDepot
      ? []
      : ([[t("shell.newProject.sumGitops"), form.gitops]] as [
          string,
          string,
        ][])),
    ...(form.channel
      ? ([[t("shell.newProject.sumSlack"), form.channel]] as [string, string][])
      : []),
  ];

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <Heading as="h1" size="xl">
        {t("shell.newProject.title")}
      </Heading>
      {/* Two columns on a phone, four beyond: at 360 px, four 78 px cells did not hold
              a number and "connectors", and the page overflowed (S23-01). */}
      <ol className="grid grid-cols-2 border border-line sm:grid-cols-4">
        {STEPS.map((label, index) => (
          <li
            key={label}
            aria-current={index === step ? "step" : undefined}
            className={cn(
              "flex min-w-0 items-center gap-3 p-3 text-xs",
              index % 2 === 1 && "border-l border-line",
              index >= 2 && "border-t border-line sm:border-t-0",
              index === 2 && "sm:border-l",
              index === step ? "text-ink" : "text-ink-muted",
            )}
          >
            <StepNumber
              value={index + 1}
              className={cn(
                index <= step && "border-accent bg-accent text-accent-ink",
              )}
            />
            <span className={cn(index === step && "font-bold")}>
              {t(label)}
            </span>
          </li>
        ))}
      </ol>

      <Card>
        {step === 0 && (
          <div className="space-y-3 text-sm">
            <fieldset className="space-y-2">
              <legend className="mb-1">
                {t("shell.newProject.kindQuestion")}
              </legend>
              <label className="flex items-start gap-2">
                <input
                  type="radio"
                  name="kind"
                  className="mt-1"
                  checked={form.sansDepot === true}
                  onChange={() => set("sansDepot", true)}
                />
                <span>
                  {t("shell.newProject.kindProcess")}
                  <span className="block text-xs text-ink-muted">
                    {t("shell.newProject.kindProcessHint")}
                  </span>
                </span>
              </label>
              <label className="flex items-start gap-2">
                <input
                  type="radio"
                  name="kind"
                  className="mt-1"
                  checked={form.sansDepot === false}
                  onChange={() => set("sansDepot", false)}
                />
                <span>
                  {t("shell.newProject.kindSoftware")}
                  <span className="block text-xs text-ink-muted">
                    {t("shell.newProject.kindSoftwareHint")}
                  </span>
                </span>
              </label>
            </fieldset>
            {form.sansDepot === false && (
              <label className="block space-y-1">
                <span>{t("shell.newProject.stackTemplate")}</span>
                <Select
                  value={form.template}
                  onChange={(event) => set("template", event.target.value)}
                  className="w-full"
                >
                  <option value="">{t("shell.newProject.noTemplate")}</option>
                  {(templates.data ?? []).map((template) => (
                    <option
                      key={`${template.name}@${template.version}`}
                      value={`${template.name}@${template.version}`}
                    >
                      {template.display}
                      {template.is_published
                        ? ""
                        : t("shell.newProject.unpublished")}
                    </option>
                  ))}
                </Select>
                <span className="block text-xs text-ink-muted">
                  {t("shell.newProject.templateHint")}
                </span>
              </label>
            )}
            {form.sansDepot !== null && !withTemplate && (
              <label className="block space-y-1">
                <span>{t("shell.common.workflow")}</span>
                <Select
                  aria-label={t("shell.common.workflow")}
                  value={form.workflow}
                  onChange={(event) => set("workflow", event.target.value)}
                  className="w-full"
                >
                  <option value="">
                    {form.sansDepot
                      ? t("shell.newProject.automaticRequest")
                      : t("shell.newProject.automaticSimple")}
                  </option>
                  {offerts.map((entry) => (
                    <option
                      key={`${entry.source}/${entry.name}`}
                      value={`${entry.source}/${entry.name}`}
                    >
                      {entry.title} — {entry.source}
                      {entry.agents.some((a) => a.resolution === "unresolved")
                        ? t("shell.newProject.agentMissing")
                        : ""}
                    </option>
                  ))}
                </Select>
                <span className="block text-xs text-ink-muted">
                  {t("shell.newProject.workflowHint")}
                </span>
              </label>
            )}
          </div>
        )}

        {step === 1 && (
          <div className="space-y-3 text-sm">
            <Field
              label={t("shell.newProject.slugLabel")}
              value={form.slug}
              onChange={(value) => set("slug", value)}
              placeholder={
                form.sansDepot
                  ? t("shell.newProject.slugProcess")
                  : "billing-api"
              }
            />
            {!slugValid && form.slug && (
              <ErrorNote>{t("shell.newProject.slugInvalid")}</ErrorNote>
            )}
            <Field
              label={t("shell.newProject.sumDisplayName")}
              value={form.name}
              onChange={(value) => set("name", value)}
              placeholder={
                form.sansDepot
                  ? t("shell.newProject.nameProcess")
                  : "Billing API"
              }
            />
            {!form.sansDepot && (
              <>
                <div className="space-y-1">
                  <span>{t("shell.newProject.sumRepository")}</span>
                  <RepositoryChoice
                    label={t("shell.newProject.sumRepository")}
                    value={form.repo}
                    onChange={(value) => set("repo", value)}
                    placeholder="acme/billing-api"
                  />
                </div>
                {!primaryValid && form.repo && (
                  <ErrorNote>{t("shell.newProject.repoInvalid")}</ErrorNote>
                )}
                <fieldset className="space-y-2">
                  <legend>{t("shell.newProject.otherRepositories")}</legend>
                  <p className="text-xs text-ink-muted">
                    {t("shell.newProject.otherRepositoriesHint")}
                  </p>
                  {others.map((row, index) => (
                    <div
                      // Adding or removing a row folds the lists of the others.
                      key={`${others.length}-${index}`}
                      className="flex flex-wrap items-start gap-2"
                    >
                      <Input
                        aria-label={t("shell.newProject.otherRepoName", {
                          n: index + 2,
                        })}
                        value={row.name}
                        placeholder="name"
                        onChange={(event) =>
                          setOthers(
                            others.map((r, i) =>
                              i === index
                                ? { ...r, name: event.target.value }
                                : r,
                            ),
                          )
                        }
                        className="w-40"
                      />
                      <div className="min-w-0 flex-1">
                        <RepositoryChoice
                          label={t("shell.newProject.otherRepoUrl", {
                            n: index + 2,
                          })}
                          value={row.url}
                          placeholder="acme/billing-ui"
                          onChange={(url) =>
                            setOthers(
                              others.map((r, i) =>
                                i === index ? { ...r, url } : r,
                              ),
                            )
                          }
                        />
                      </div>
                      <Button
                        size="sm"
                        aria-label={t("shell.newProject.otherRepoRemove", {
                          n: index + 2,
                        })}
                        onClick={() =>
                          setOthers(others.filter((_, i) => i !== index))
                        }
                      >
                        ×
                      </Button>
                    </div>
                  ))}
                  <Button
                    size="sm"
                    onClick={() =>
                      setOthers([...others, { name: "", url: "" }])
                    }
                  >
                    {t("shell.newProject.addRepository")}
                  </Button>
                  {/* A row just added is blank, not wrong: what is awaited is said beside Next. */}
                  {othersProblem && others.every((row) => row.url) && (
                    <ErrorNote>
                      {othersProblem.kind === "invalidUrl"
                        ? t("shell.newProject.repoInvalid")
                        : othersProblem.kind === "needName"
                          ? t("project.general.needName")
                          : othersProblem.kind === "twice"
                            ? t("project.general.twice", {
                                name: othersProblem.name,
                              })
                            : t("shell.newProject.twiceUrl", {
                                url: othersProblem.url,
                              })}
                    </ErrorNote>
                  )}
                </fieldset>
                <label className="block space-y-1">
                  <span>{t("shell.newProject.sumLanguage")}</span>
                  <Select
                    value={form.language}
                    onChange={(event) => set("language", event.target.value)}
                    className="w-full"
                  >
                    {["python", "node", "go", "java", "dotnet", "other"].map(
                      (language) => (
                        <option key={language} value={language}>
                          {language}
                        </option>
                      ),
                    )}
                  </Select>
                </label>
              </>
            )}
          </div>
        )}

        {step === 2 && (
          <div className="space-y-3 text-sm">
            <label className="block space-y-1">
              <span>{t("shell.newProject.trackerLabel")}</span>
              <Select
                value={form.tracker}
                onChange={(event) => {
                  set("tracker", event.target.value);
                  setTrackerBody(null);
                }}
                className="w-full"
              >
                {TRACKERS.map((tracker) => (
                  <option key={tracker.value} value={tracker.value}>
                    {trackerLabel(tracker)}
                  </option>
                ))}
              </Select>
            </label>
            {trackerToSet && trackerType && (
              <div data-testid="tracker-settings">
                <ConnectorForm
                  key={form.tracker}
                  types={[trackerType]}
                  project={
                    form.sansDepot
                      ? undefined
                      : { config: { delivery } as ProjectConfigLike }
                  }
                  onSave={async (body) => setTrackerBody(body)}
                  onSecret={async () => undefined}
                  onClearSecret={async () => undefined}
                />
                {trackerBody && (
                  <p
                    className="mt-1 text-xs text-ink-muted"
                    data-testid="tracker-settings-kept"
                  >
                    {t("shell.newProject.settingsKept")}
                  </p>
                )}
              </div>
            )}
            {!form.sansDepot && (
              <Field
                label={t("shell.newProject.gitopsLabel")}
                value={form.gitops}
                onChange={(value) => set("gitops", value)}
                placeholder="https://github.com/acme/billing-api-gitops.git"
              />
            )}
            <Field
              label={t("shell.newProject.slackLabel")}
              value={form.channel}
              onChange={(value) => set("channel", value)}
              placeholder="#people-ops"
            />
            <p className="text-xs text-ink-muted">
              {t("shell.newProject.secretsNote")}
              {form.sansDepot
                ? t("shell.newProject.otherProcess")
                : t(
                    scmComes
                      ? "shell.newProject.otherWithScm"
                      : "shell.newProject.otherSoftware",
                  )}
            </p>
          </div>
        )}

        {step === 3 && (
          <dl className="space-y-2 text-sm" data-testid="summary">
            {recapitulatif.map(([libelle, valeur]) => (
              <div key={libelle} className="flex justify-between gap-4">
                <dt className="text-ink-muted">{libelle}</dt>
                <dd className="min-w-0 break-all text-right">
                  {valeur || "—"}
                </dd>
              </div>
            ))}
          </dl>
        )}

        {error && (
          <ErrorNote>
            {error}
            {fait.projet && (
              <>
                {" "}
                {t("shell.newProject.retryNote")}{" "}
                <Link href={`/p/${fait.projet.slug}`}>
                  {t("shell.newProject.openProject")}
                </Link>
                .
              </>
            )}
          </ErrorNote>
        )}

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <Button
            onClick={() => setStep((current) => Math.max(0, current - 1))}
            // The project exists: going back to change its identifier would not rename it.
            disabled={step === 0 || fait.projet !== null}
          >
            {t("shell.newProject.previous")}
          </Button>
          {waitingReason && (
            <p className="ml-auto text-xs text-ink-muted" id="raison-d-attente">
              {waitingReason}
            </p>
          )}
          {step < STEPS.length - 1 ? (
            <Button
              tone="primary"
              onClick={() => setStep((current) => current + 1)}
              disabled={waitingReason !== null}
              aria-describedby={waitingReason ? "raison-d-attente" : undefined}
            >
              {t("shell.newProject.next")}
            </Button>
          ) : (
            <Button
              tone="primary"
              onClick={create}
              disabled={busy || !slugValid || !repoValid}
            >
              {fait.projet
                ? t("shell.newProject.retry")
                : withTemplate
                  ? t("shell.newProject.createProvision")
                  : t("shell.newProject.create")}
            </Button>
          )}
        </div>
      </Card>
    </div>
  );
}

function Field({
  label,
  value,
  onChange,
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}) {
  return (
    <label className="block space-y-1">
      <span>{label}</span>
      <Input
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="w-full"
      />
    </label>
  );
}

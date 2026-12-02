// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { moveWorkflow } from "@/components/workflows/rename";
import { RoutingCalibrationCard } from "@/components/workflows/routing-calibration";
import { cn } from "@/lib/cn";
import { workflowHueClasses } from "@/lib/workflow-hue";
import { Workflow as WorkflowIcon } from "lucide-react";
import {
  Badge,
  Button,
  buttonClasses,
  Card,
  Empty,
  ErrorNote,
  Field,
  ReadState,
  Input,
  EngineSentence,
  Select,
  Textarea,
} from "@/components/ui";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import type {
  RoutingPreview,
  WorkflowRouting,
  WorkflowSummary,
} from "@/lib/types";
import {
  RESERVED_WORKFLOW_NAMES,
  workflowNameError,
} from "@/lib/workflow-name";
import { useMessages, type MessageKey } from "@/lib/i18n";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;

type Rule = WorkflowRouting["rules"][number];
type Strategy = NonNullable<WorkflowRouting["strategy"]>;

/** The three strategies of ADR 0116, each in one sentence. */
const STRATEGIES: Array<{
  value: Strategy;
  label: MessageKey;
  says: MessageKey;
}> = [
  {
    value: "labels",
    label: "project.workflows.strategyLabels",
    says: "project.workflows.strategyLabelsSays",
  },
  {
    value: "rules_then_llm",
    label: "project.workflows.strategyRulesLlm",
    says: "project.workflows.strategyRulesLlmSays",
  },
  {
    value: "llm",
    label: "project.workflows.strategyLlm",
    says: "project.workflows.strategyLlmSays",
  },
];

/** A routing rule's conditions, in plain words: "labelled incident", "type Bug". */
function condition(rule: Rule, t: Translate): string {
  const parts: string[] = [];
  if (rule.when.labels_any?.length)
    parts.push(
      t("project.workflows.labelledAny", {
        labels: rule.when.labels_any.join(t("project.workflows.or")),
      }),
    );
  if (rule.when.labels_all?.length)
    parts.push(
      t("project.workflows.labelledAny", {
        labels: rule.when.labels_all.join(t("project.workflows.and")),
      }),
    );
  if (rule.when.item_type)
    parts.push(t("project.workflows.ofType", { type: rule.when.item_type }));
  return parts.join(", ") || t("project.workflows.always");
}

/** "incident, sev1" -> ["incident", "sev1"]: labels, with no blank and no duplicate. */
function labelsOf(text: string): string[] {
  return [
    ...new Set(
      text
        .split(",")
        .map((e) => e.trim())
        .filter(Boolean),
    ),
  ];
}

/**
 * The project's workflows (ADR 0031): a project carries as many as it has processes: arrival and
 * departure for an HR project, delivery and hotfix for a product team. Each card gives its
 * active version, whether it is the default, what is routed to it and how many tickets are pinned to it.
 *
 * The API already knew how to choose the default, route by label or by type, and deactivate a workflow;
 * the console could only say so (second pass of 8 Oct, S23-13). These three gestures are here.
 */
export default function WorkflowsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const client = useQueryClient();
  const { t } = useMessages();
  const workflows = useQuery({
    queryKey: ["workflows", slug],
    queryFn: () => api.workflows(slug),
  });
  const routing = useQuery({
    queryKey: ["workflow-routing", slug],
    queryFn: () => api.workflowRouting(slug),
  });
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });

  async function relire() {
    await client.invalidateQueries({ queryKey: ["workflow-routing", slug] });
    await client.invalidateQueries({ queryKey: ["workflows", slug] });
  }

  if (workflows.error) return <ErrorNote>{String(workflows.error)}</ErrorNote>;
  const rules = routing.data?.rules ?? [];
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <p className="max-w-2xl text-sm text-ink-muted">
          {t("project.workflows.intro")}
        </p>
        <div className="flex flex-wrap gap-2">
          <Link
            href={`/p/${slug}/workflows/library`}
            className={buttonClasses("secondary", "sm")}
          >
            {t("project.workflows.browse")}
          </Link>
          <Link
            href={`/p/${slug}/workflows/new`}
            className={buttonClasses("secondary", "sm")}
          >
            {t("project.workflows.new")}
          </Link>
        </div>
      </div>

      {workflows.data?.length === 0 && (
        <Empty
          title={t("project.workflows.noneTitle")}
          icon={WorkflowIcon}
          hue={2}
        >
          {t("project.workflows.none")}
        </Empty>
      )}
      <ul
        className="grid gap-4 md:grid-cols-2"
        aria-label={t("project.workflows.label")}
      >
        {workflows.data?.map((workflow) => (
          <li key={workflow.name}>
            <WorkflowCard
              slug={slug}
              org={project.data?.org ?? ""}
              workflow={workflow}
              taken={workflows.data?.map((w) => w.name) ?? []}
              routing={routing.data}
              routed={rules.filter((rule) => rule.workflow === workflow.name)}
              onChange={relire}
            />
          </li>
        ))}
      </ul>

      <Card title={t("project.workflows.routing")}>
        {!routing.data || !workflows.data ? (
          <>
            <ReadState
              lecture={routing}
              quoi={t("project.workflows.readRouting")}
            />
            <ReadState
              lecture={workflows}
              quoi={t("project.workflows.readWorkflows")}
            />
          </>
        ) : (
          <Routing
            slug={slug}
            routing={routing.data}
            workflows={workflows.data}
            onChange={relire}
          />
        )}
      </Card>
      {/* How good the saved routing's model was, once a strategy asks one (ADR 0123 §4, S52-12). */}
      {routing.data && (routing.data.strategy ?? "labels") !== "labels" && (
        <Card title={t("project.workflows.howGood")}>
          <RoutingCalibrationCard slug={slug} />
        </Card>
      )}
      {routing.data && workflows.data && workflows.data.length > 0 && (
        <Card title={t("project.workflows.try")}>
          <TryRouting slug={slug} />
        </Card>
      )}
    </div>
  );
}

function WorkflowCard({
  slug,
  org,
  workflow,
  taken,
  routing,
  routed,
  onChange,
}: {
  slug: string;
  org: string;
  workflow: WorkflowSummary;
  taken: string[];
  routing: WorkflowRouting | undefined;
  routed: Rule[];
  onChange: () => Promise<void>;
}) {
  const { t } = useMessages();
  const name = workflow.name;
  // A console page took its name (S55-15): its link would open that page, never this workflow.
  const hidden = RESERVED_WORKFLOW_NAMES.includes(name);
  // What the API would refuse, said beforehand: the default and a rule's target cannot be deactivated.
  const whyNot = workflow.is_default
    ? t("project.workflows.defaultCannot")
    : routed.length > 0
      ? t("project.workflows.ruleSends")
      : null;
  return (
    <Card
      // Its own colour on its edge and its dot (ADR 0120): the same as on the board and on its tickets.
      className={cn("border-t-4", workflowHueClasses(name).stripe)}
      title={
        <span className="inline-flex items-center gap-2">
          <span
            aria-hidden
            className={cn(
              "size-2.5 shrink-0 rounded-full",
              workflowHueClasses(name).solid,
            )}
          />
          {hidden ? (
            <span data-verbatim>{name}</span>
          ) : (
            <Link
              href={`/p/${slug}/workflows/${encodeURIComponent(name)}`}
              className="hover:underline"
            >
              {name}
            </Link>
          )}
        </span>
      }
      action={
        workflow.is_default ? (
          <Badge tone="neutral" title={t("workflow.timing.defaultHint")}>
            {t("project.workflows.default")}
          </Badge>
        ) : undefined
      }
    >
      <dl
        className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm"
        data-testid={`workflow-card-${name}`}
      >
        <dt className="text-ink-muted">
          {t("project.workflows.activeVersion")}
        </dt>
        <dd>v{workflow.version}</dd>
        <dt className="text-ink-muted">{t("project.workflows.openItems")}</dt>
        <dd>{workflow.open_items}</dd>
        <dt className="text-ink-muted">{t("project.workflows.routedHere")}</dt>
        <dd>
          {[
            ...routed.map((rule) => condition(rule, t)),
            ...((routing?.strategy ?? "labels") !== "labels"
              ? [t("project.workflows.whenModel")]
              : []),
          ].join("; ") ||
            (workflow.is_default
              ? t("project.workflows.whatever")
              : t("project.workflows.onlyNamed"))}
        </dd>
        {workflow.created_by && (
          <>
            <dt className="text-ink-muted">
              {t("project.workflows.published")}
            </dt>
            <dd>
              {workflow.created_by}
              {workflow.updated_at ? `, ${shortDate(workflow.updated_at)}` : ""}
            </dd>
          </>
        )}
      </dl>
      {hidden && (
        <RenameHidden
          slug={slug}
          name={name}
          taken={taken}
          onChange={onChange}
        />
      )}
      {!workflow.is_default && (
        <div className="mt-4 flex flex-wrap items-start gap-2 border-t border-line pt-3">
          {routing && (
            <ConfirmedGesture
              ton="primary"
              question={t("project.workflows.makeDefaultQuestion", { name })}
              confirmer={t("project.workflows.makeDefaultConfirm", { name })}
              action={async () => {
                await api.putWorkflowRouting(slug, {
                  ...routing,
                  default: name,
                });
                await onChange();
              }}
            >
              {t("project.workflows.makeDefault")}
            </ConfirmedGesture>
          )}
          {whyNot ? (
            <p className="self-center text-xs text-ink-muted">{whyNot}</p>
          ) : (
            <ConfirmedGesture
              tonDuBouton="danger"
              question={t(
                workflow.open_items === 1
                  ? "project.workflows.deactivateQuestionOne"
                  : "project.workflows.deactivateQuestionMany",
                { name, count: workflow.open_items ?? 0 },
              )}
              confirmer={t("project.workflows.deactivateConfirm", { name })}
              action={async () => {
                await api.deactivateWorkflow(slug, name);
                await onChange();
              }}
            >
              {t("project.workflows.deactivate")}
            </ConfirmedGesture>
          )}
        </div>
      )}
      {workflow.can_share && org && (
        // Shown only when the server says so (ADR 0074); sharing copies this version (ADR 0111 §4).
        <div className="mt-3 border-t border-line pt-3">
          <ConfirmedGesture
            question={t("project.workflows.shareQuestion", {
              name,
              version: workflow.version ?? "",
              org,
            })}
            confirmer={t("project.workflows.shareConfirm", { name })}
            action={async () => {
              await api.shareWorkflow(org, { project: slug, name: name });
              await onChange();
            }}
          >
            {t("project.workflows.share")}
          </ConfirmedGesture>
        </div>
      )}
    </Card>
  );
}

/**
 * The way out for a workflow published under a name a console page now takes (S55-18): its page cannot
 * be opened, so it is renamed from here — published under the new name, its routing moved, the old
 * name deactivated (`moveWorkflow`).
 */
function RenameHidden({
  slug,
  name,
  taken,
  onChange,
}: {
  slug: string;
  name: string;
  taken: string[];
  onChange: () => Promise<void>;
}) {
  const { t } = useMessages();
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const problem = next
    ? (workflowNameError(next) ??
      (taken.includes(next)
        ? t("project.workflows.nameTaken", { name: next })
        : undefined))
    : undefined;
  async function submit() {
    if (!next || problem) return;
    setBusy(true);
    setError(null);
    try {
      await moveWorkflow(slug, name, next);
      await onChange();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("project.workflows.renameRefused"),
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="mt-4 space-y-2 border-t border-line pt-3 text-sm"
      aria-label={t("project.workflows.renameLabel", { name })}
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <p data-testid={`workflow-hidden-${name}`}>
        {t("project.workflows.hidden")}
      </p>
      <Field label={t("project.workflows.newName")} error={problem}>
        {(props) => (
          <Input
            {...props}
            value={next}
            onChange={(event) => setNext(event.target.value)}
          />
        )}
      </Field>
      <Button
        size="sm"
        type="submit"
        disabled={busy || !next || Boolean(problem)}
      >
        {t("project.workflows.rename", { name })}
      </Button>
      {error && (
        <ErrorNote>
          <EngineSentence text={error} />
        </ErrorNote>
      )}
    </form>
  );
}

/**
 * The routing rules, in their order: the first that matches wins. They are changed in a
 * draft, and saved in one gesture: a rule removed by mistake does not leave alone.
 *
 * A rule is edited in place: "Edit" loads it into the form, which then updates it instead of adding
 * one. The default is part of the same draft, so a project with none can choose it here.
 */
function Routing({
  slug,
  routing,
  workflows,
  onChange,
}: {
  slug: string;
  routing: WorkflowRouting;
  workflows: WorkflowSummary[];
  onChange: () => Promise<void>;
}) {
  const { t } = useMessages();
  const names = workflows.map((w) => w.name);
  const [regles, setRegles] = useState<Rule[] | null>(null);
  const courantes = regles ?? routing.rules;
  const [defaultDraft, setDefaultDraft] = useState<string | null>(null);
  const currentDefault = defaultDraft ?? routing.default;
  const [strategyDraft, setStrategyDraft] = useState<Strategy | null>(null);
  const currentStrategy: Strategy =
    strategyDraft ?? routing.strategy ?? "labels";
  const [hintsDraft, setHintsDraft] = useState<Record<string, string> | null>(
    null,
  );
  const currentHints = hintsDraft ?? routing.hints ?? {};
  // The minimum confidence as typed: "" keeps every answer (ADR 0121).
  const [confidenceDraft, setConfidenceDraft] = useState<string | null>(null);
  const savedConfidence =
    routing.min_confidence == null ? "" : String(routing.min_confidence);
  const currentConfidence = confidenceDraft ?? savedConfidence;
  const parsedConfidence =
    currentConfidence.trim() === "" ? null : Number(currentConfidence);
  const confidenceValid =
    parsedConfidence === null ||
    (Number.isFinite(parsedConfidence) &&
      parsedConfidence >= 0 &&
      parsedConfidence <= 1);
  const [labels, setLabels] = useState("");
  const [labelsAll, setLabelsAll] = useState("");
  const [type, setType] = useState("");
  const [cible, setCible] = useState("");
  const [editing, setEditing] = useState<number | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const chosenTarget =
    cible || names.find((n) => n !== currentDefault) || names[0] || "";
  const newRule: Rule = {
    when: {
      labels_any: labelsOf(labels),
      labels_all: labelsOf(labelsAll),
      item_type: type.trim() || null,
    },
    workflow: chosenTarget,
  };
  const ajoutable =
    Boolean(chosenTarget) &&
    (newRule.when.labels_any!.length > 0 ||
      newRule.when.labels_all!.length > 0 ||
      Boolean(newRule.when.item_type));
  const dirty =
    regles !== null ||
    defaultDraft !== null ||
    strategyDraft !== null ||
    hintsDraft !== null ||
    confidenceDraft !== null;

  function changer(suivantes: Rule[]) {
    setMessage(null);
    setRegles(suivantes);
  }
  function deplacer(index: number, sens: -1 | 1) {
    const suivantes = [...courantes];
    const [rule] = suivantes.splice(index, 1);
    suivantes.splice(index + sens, 0, rule!);
    changer(suivantes);
  }
  function resetForm() {
    setEditing(null);
    setLabels("");
    setLabelsAll("");
    setType("");
    setCible("");
  }
  function edit(index: number) {
    const rule = courantes[index]!;
    setEditing(index);
    setLabels((rule.when.labels_any ?? []).join(", "));
    setLabelsAll((rule.when.labels_all ?? []).join(", "));
    setType(rule.when.item_type ?? "");
    setCible(rule.workflow);
  }
  function discard() {
    setRegles(null);
    setDefaultDraft(null);
    setStrategyDraft(null);
    setHintsDraft(null);
    setConfidenceDraft(null);
    resetForm();
  }

  async function enregistrer() {
    if (!dirty || !currentDefault || !confidenceValid) return;
    setOccupe(true);
    setErreur(null);
    try {
      await api.putWorkflowRouting(slug, {
        default: currentDefault,
        rules: courantes,
        strategy: currentStrategy,
        hints: currentHints,
        // Absent: unchanged. Sent only once it was changed here.
        ...(confidenceDraft !== null
          ? { min_confidence: parsedConfidence }
          : {}),
      });
      setRegles(null);
      setDefaultDraft(null);
      setStrategyDraft(null);
      setHintsDraft(null);
      setConfidenceDraft(null);
      setMessage(t("project.workflows.saved"));
      await onChange();
    } catch (cause) {
      setErreur(
        cause instanceof Error ? cause.message : t("project.workflows.refused"),
      );
    } finally {
      setOccupe(false);
    }
  }

  return (
    <div className="space-y-4 text-sm">
      <label className="flex flex-wrap items-center gap-2">
        <span className="text-ink-muted">
          {t("project.workflows.strategy")}
        </span>
        <Select
          value={currentStrategy}
          onChange={(event) => {
            setMessage(null);
            const next = event.target.value as Strategy;
            setStrategyDraft(
              next === (routing.strategy ?? "labels") ? null : next,
            );
          }}
          className="w-auto"
        >
          {STRATEGIES.map((s) => (
            <option key={s.value} value={s.value}>
              {t(s.label)}
            </option>
          ))}
        </Select>
      </label>
      <p className="text-ink-muted" data-testid="strategy-says">
        {t(STRATEGIES.find((s) => s.value === currentStrategy)!.says)}{" "}
        {t("project.workflows.namedAlways")}
      </p>
      <label className="flex flex-wrap items-center gap-2">
        <span className="text-ink-muted">
          {t("project.workflows.defaultWorkflow")}
        </span>
        <Select
          value={currentDefault}
          onChange={(event) => {
            setMessage(null);
            setDefaultDraft(
              event.target.value === routing.default
                ? null
                : event.target.value,
            );
          }}
          className="w-auto"
        >
          {!currentDefault && (
            <option value="" disabled>
              {t("project.workflows.chooseDefault")}
            </option>
          )}
          {names.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </Select>
      </label>
      {courantes.length === 0 ? (
        <p className="text-ink-muted">{t("project.workflows.noRule")}</p>
      ) : (
        <ol
          className="divide-y divide-line border-y border-line"
          aria-label={t("project.workflows.rules")}
          data-testid="rules"
        >
          {courantes.map((rule, index) => (
            <li
              key={`${index}-${rule.workflow}`}
              className={`flex flex-wrap items-center gap-2 py-2 ${editing === index ? "bg-surface-muted" : ""}`}
              aria-current={editing === index ? "true" : undefined}
            >
              <span className="w-5 text-ink-muted">{index + 1}.</span>
              <span className="min-w-0 flex-1">
                {condition(rule, t)} → <strong>{rule.workflow}</strong>
              </span>
              <Button
                size="sm"
                aria-label={t("project.workflows.editRule", { n: index + 1 })}
                onClick={() => edit(index)}
                disabled={editing !== null}
              >
                {t("project.workflows.edit")}
              </Button>
              <Button
                size="sm"
                aria-label={t("project.workflows.upRule", { n: index + 1 })}
                onClick={() => deplacer(index, -1)}
                disabled={index === 0 || editing !== null}
              >
                {t("project.workflows.up")}
              </Button>
              <Button
                size="sm"
                aria-label={t("project.workflows.downRule", { n: index + 1 })}
                onClick={() => deplacer(index, 1)}
                disabled={index === courantes.length - 1 || editing !== null}
              >
                {t("project.workflows.down")}
              </Button>
              <Button
                size="sm"
                aria-label={t("project.workflows.removeRule", { n: index + 1 })}
                onClick={() => changer(courantes.filter((_, i) => i !== index))}
                disabled={editing !== null}
              >
                {t("project.workflows.remove")}
              </Button>
            </li>
          ))}
        </ol>
      )}

      <form
        className="flex flex-wrap items-end gap-2"
        aria-label={
          editing === null
            ? t("project.workflows.newRule")
            : t("project.workflows.editRoutingRule", { n: editing + 1 })
        }
        onSubmit={(event) => {
          event.preventDefault();
          if (!ajoutable) return;
          changer(
            editing === null
              ? [...courantes, newRule]
              : courantes.map((r, i) => (i === editing ? newRule : r)),
          );
          resetForm();
        }}
      >
        <label className="flex min-w-0 flex-col gap-1">
          <span className="text-xs text-ink-muted">
            {t("project.workflows.labelledAnyOf")}
          </span>
          <Input
            value={labels}
            onChange={(event) => setLabels(event.target.value)}
            placeholder="incident, sev1"
            className="w-auto"
          />
        </label>
        <label className="flex min-w-0 flex-col gap-1">
          <span className="text-xs text-ink-muted">
            {t("project.workflows.labelledAllOf")}
          </span>
          <Input
            value={labelsAll}
            onChange={(event) => setLabelsAll(event.target.value)}
            placeholder="customer, urgent"
            className="w-auto"
          />
        </label>
        <label className="flex min-w-0 flex-col gap-1">
          <span className="text-xs text-ink-muted">
            {t("project.workflows.ofTypeLabel")}
          </span>
          <Input
            value={type}
            onChange={(event) => setType(event.target.value)}
            placeholder="Bug"
            className="w-auto"
          />
        </label>
        <label className="flex min-w-0 flex-col gap-1">
          <span className="text-xs text-ink-muted">
            {t("project.workflows.goesTo")}
          </span>
          <Select
            value={chosenTarget}
            onChange={(event) => setCible(event.target.value)}
            className="w-auto"
          >
            {names.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </Select>
        </label>
        <Button
          size="sm"
          type="submit"
          disabled={!ajoutable}
          aria-describedby="regle-incomplete"
        >
          {editing === null
            ? t("project.workflows.addRule")
            : t("project.workflows.updateRule", { n: editing + 1 })}
        </Button>
        {editing !== null && (
          <Button size="sm" onClick={resetForm}>
            {t("project.workflows.cancel")}
          </Button>
        )}
        {!ajoutable && (
          <span
            id="regle-incomplete"
            className="self-center text-xs text-ink-muted"
          >
            {t("project.workflows.needsLabel")}
          </span>
        )}
      </form>

      {currentStrategy !== "labels" && (
        <fieldset
          className="space-y-3 border-t border-line pt-3"
          aria-label={t("project.workflows.modelReads")}
        >
          <legend className="text-xs text-ink-muted">
            {t("project.workflows.modelReadsLegend")}
          </legend>
          {workflows.map((w) => (
            <label key={w.name} className="block space-y-1">
              <span className="font-medium">{w.name}</span>
              <span className="block text-xs text-ink-muted">
                {w.description || t("project.workflows.noDescription")}
              </span>
              <Textarea
                rows={2}
                maxLength={500}
                aria-label={t("project.workflows.hintFor", { name: w.name })}
                value={currentHints[w.name] ?? ""}
                placeholder={t("project.workflows.hintPlaceholder")}
                onChange={(event) => {
                  setMessage(null);
                  setHintsDraft({
                    ...currentHints,
                    [w.name]: event.target.value,
                  });
                }}
                className="w-full"
              />
            </label>
          ))}
          <label className="block space-y-1">
            <span className="font-medium">
              {t("project.workflows.minConfidence")}
            </span>
            <span
              id="min-confidence-says"
              className="block text-xs text-ink-muted"
            >
              {t("project.workflows.minConfidenceSays")}
            </span>
            <Input
              type="number"
              inputMode="decimal"
              min={0}
              max={1}
              step={0.05}
              aria-label={t("project.workflows.minConfidence")}
              aria-describedby="min-confidence-says"
              aria-invalid={!confidenceValid}
              value={currentConfidence}
              placeholder="0.5"
              onChange={(event) => {
                setMessage(null);
                setConfidenceDraft(
                  event.target.value === savedConfidence
                    ? null
                    : event.target.value,
                );
              }}
              className="w-32"
            />
            {!confidenceValid && (
              <span className="block text-xs text-danger">
                {t("project.workflows.probability")}
              </span>
            )}
          </label>
        </fieldset>
      )}

      {dirty && (
        <div className="flex flex-wrap items-center gap-2 border border-line border-l-2 border-l-accent p-2">
          <span className="flex-1">
            {currentDefault
              ? t("project.workflows.unsaved")
              : t("project.workflows.chooseBeforeSaving")}
          </span>
          <Button size="sm" onClick={discard} disabled={occupe}>
            {t("project.workflows.discard")}
          </Button>
          <Button
            size="sm"
            tone="primary"
            onClick={() => void enregistrer()}
            disabled={
              occupe || !currentDefault || editing !== null || !confidenceValid
            }
          >
            {t("project.workflows.save")}
          </Button>
        </div>
      )}
      {erreur && (
        <ErrorNote>
          <EngineSentence text={erreur} />
        </ErrorNote>
      )}
      {message && <p role="status">{message}</p>}
    </div>
  );
}

/** Where a request would be born, with the saved routing (ADR 0116): nothing is created. */
function TryRouting({ slug }: { slug: string }) {
  const { t } = useMessages();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [labels, setLabels] = useState("");
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [answer, setAnswer] = useState<RoutingPreview | null>(null);

  async function essayer() {
    setOccupe(true);
    setErreur(null);
    try {
      setAnswer(
        await api.previewWorkflowRouting(slug, {
          title: title.trim(),
          body: body.trim() || null,
          labels: labelsOf(labels),
        }),
      );
    } catch (cause) {
      setErreur(
        cause instanceof Error ? cause.message : t("project.workflows.refused"),
      );
    } finally {
      setOccupe(false);
    }
  }

  const BY: Record<RoutingPreview["by"], string> = {
    explicit: t("project.workflows.byExplicit"),
    rule: t("project.workflows.byRule"),
    llm: t("project.workflows.byLlm"),
    default: t("project.workflows.byDefault"),
  };
  return (
    <form
      className="space-y-2 text-sm"
      aria-label={t("project.workflows.try")}
      onSubmit={(event) => {
        event.preventDefault();
        if (title.trim()) void essayer();
      }}
    >
      <p className="text-ink-muted">{t("project.workflows.tryLead")}</p>
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("project.workflows.title")}
        </span>
        <Input
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          className="w-full"
        />
      </label>
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("project.workflows.description")}
        </span>
        <Textarea
          rows={3}
          value={body}
          onChange={(event) => setBody(event.target.value)}
          className="w-full"
        />
      </label>
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("project.workflows.labels")}
        </span>
        <Input
          value={labels}
          onChange={(event) => setLabels(event.target.value)}
          placeholder="incident, sev1"
          className="w-full"
        />
      </label>
      <Button size="sm" type="submit" disabled={occupe || !title.trim()}>
        {t("project.workflows.tryButton")}
      </Button>
      {answer && (
        <p role="status" data-testid="routing-preview">
          →{" "}
          <strong>
            {answer.workflow ?? t("project.workflows.noWorkflow")}
          </strong>{" "}
          ({BY[answer.by]}){answer.reason ? `: ${answer.reason}` : ""}
          {answer.model ? ` — ${answer.model}` : ""}
          {answer.confidence != null
            ? t("project.workflows.confidence", {
                value: answer.confidence.toFixed(2),
              })
            : ""}
        </p>
      )}
      {erreur && (
        <ErrorNote>
          <EngineSentence text={erreur} />
        </ErrorNote>
      )}
    </form>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { Button, Input, Select } from "@/components/ui";
import {
  CONFIDENCE_SUFFIX,
  DEFAULT_DECISION_MODEL,
  DEFAULT_DECISION_TIMEOUT_SECONDS,
  type WorkflowDecisionActor,
  type WorkflowDecisionQuestion,
} from "@/components/workflows/document";
import { operations } from "@/components/workflows/operations";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import type { WorkflowOperation } from "@/lib/types";

const english: Translate = (key, values) => translate("en", key, values);

/** What a decision may send (the contract's pattern, ADR 0121): nothing else reaches the model. */
export const DECISION_STATE =
  /^(title|description|labels|type|fields\.[a-z][a-z0-9_]{0,63}|outputs\.[a-z][a-z0-9_]{0,63})$/;
/** The work item's own sources, offered in one click; `fields.<name>` and `outputs.<name>` are typed. */
export const FIXED_STATE_SOURCES = [
  "title",
  "description",
  "labels",
  "type",
] as const;
const QUESTION_NAME = /^[a-z][a-z0-9_]{0,40}$/;
const ROLE = /^[a-z][a-z0-9_]{1,31}$/;
const MAX_STATE = 32;
const MAX_QUESTIONS = 16;
const MAX_TIMEOUT_SECONDS = 120;

export type QuestionType = WorkflowDecisionQuestion["type"];
/** A question as the form edits it: its options or levels as one comma-separated line. */
export type QuestionRow = {
  name: string;
  type: QuestionType;
  instructions: string;
  values: string;
};
export type DecisionDraft = {
  role: string;
  model: string;
  state: string[];
  questions: QuestionRow[];
  timeout: string;
};

const QUESTION_TYPES: { value: QuestionType; label: MessageKey }[] = [
  { value: "yes_no", label: "workflow.decision.typeYesNo" },
  { value: "choice", label: "workflow.decision.typeChoice" },
  { value: "score", label: "workflow.decision.typeScore" },
];

const EMPTY_QUESTION: QuestionRow = {
  name: "",
  type: "yes_no",
  instructions: "",
  values: "",
};

function split(values: string): string[] {
  return values
    .split(",")
    .map((v) => v.trim())
    .filter(Boolean);
}

/** The form's starting point: an existing decision actor, or a new one with the contract's defaults. */
export function draftOf(actor?: WorkflowDecisionActor): DecisionDraft {
  if (!actor)
    return {
      role: "",
      model: DEFAULT_DECISION_MODEL,
      state: ["title", "description"],
      questions: [{ ...EMPTY_QUESTION }],
      timeout: "",
    };
  return {
    role: actor.role,
    model: actor.model ?? DEFAULT_DECISION_MODEL,
    state: [...actor.state],
    questions: Object.entries(actor.questions).map(([name, q]) => ({
      name,
      type: q.type,
      instructions: q.instructions,
      values:
        q.type === "choice"
          ? q.options.join(", ")
          : q.type === "score"
            ? q.levels.join(", ")
            : "",
    })),
    timeout:
      actor.timeout_seconds !== undefined ? String(actor.timeout_seconds) : "",
  };
}

/** The questions as the workflow writes them. */
export function questionsOf(
  rows: QuestionRow[],
): Record<string, WorkflowDecisionQuestion> {
  const questions: Record<string, WorkflowDecisionQuestion> = {};
  for (const row of rows) {
    const instructions = row.instructions.trim();
    questions[row.name] =
      row.type === "choice"
        ? { type: "choice", instructions, options: split(row.values) }
        : row.type === "score"
          ? { type: "score", instructions, levels: split(row.values) }
          : { type: "yes_no", instructions };
  }
  return questions;
}

/** What the contract would refuse, in words, before the engine says it (ADR 0121). Empty: the draft can be written. */
export function decisionProblems(
  draft: DecisionDraft,
  t: Translate = english,
): string[] {
  const problems: string[] = [];
  if (!ROLE.test(draft.role)) problems.push(t("workflow.decision.problemRole"));
  if (!draft.model.trim()) problems.push(t("workflow.decision.problemModel"));
  if (draft.state.length === 0)
    problems.push(t("workflow.decision.problemNoSource"));
  if (draft.state.length > MAX_STATE)
    problems.push(
      t("workflow.decision.problemTooManySources", { max: MAX_STATE }),
    );
  if (draft.questions.length === 0)
    problems.push(t("workflow.decision.problemNoQuestion"));
  if (draft.questions.length > MAX_QUESTIONS)
    problems.push(
      t("workflow.decision.problemTooManyQuestions", { max: MAX_QUESTIONS }),
    );
  const names = draft.questions.map((q) => q.name);
  draft.questions.forEach((q, i) => {
    const n = i + 1;
    if (!QUESTION_NAME.test(q.name))
      problems.push(t("workflow.decision.problemQuestionName", { n }));
    else if (names.indexOf(q.name) !== i)
      problems.push(
        t("workflow.decision.problemQuestionTaken", { n, name: q.name }),
      );
    else if (
      names.includes(`${q.name}${CONFIDENCE_SUFFIX}`) ||
      (q.name.endsWith(CONFIDENCE_SUFFIX) &&
        names.includes(q.name.slice(0, -CONFIDENCE_SUFFIX.length)))
    )
      problems.push(
        t("workflow.decision.problemQuestionCollides", {
          n,
          name: q.name,
          suffix: CONFIDENCE_SUFFIX,
        }),
      );
    if (!q.instructions.trim())
      problems.push(t("workflow.decision.problemQuestionAsk", { n }));
    else if (q.instructions.length > 2000)
      problems.push(t("workflow.decision.problemQuestionLong", { n }));
    const values = split(q.values);
    if (q.type === "choice" && (values.length < 2 || values.length > 100))
      problems.push(t("workflow.decision.problemChoice", { n }));
    if (q.type === "score" && (values.length < 2 || values.length > 10))
      problems.push(t("workflow.decision.problemScore", { n }));
    if (q.type !== "yes_no" && new Set(values).size !== values.length)
      problems.push(t("workflow.decision.problemOnce", { n }));
  });
  if (draft.timeout !== "") {
    const seconds = Number(draft.timeout);
    if (
      !Number.isInteger(seconds) ||
      seconds < 1 ||
      seconds > MAX_TIMEOUT_SECONDS
    )
      problems.push(
        t("workflow.decision.problemTimeout", { max: MAX_TIMEOUT_SECONDS }),
      );
  }
  return problems;
}

/** The actor a new decision step adds, in the contract's shape. */
export function decisionSpec(draft: DecisionDraft): Record<string, unknown> {
  return {
    type: "decision",
    role: draft.role,
    model: draft.model.trim(),
    state: draft.state,
    questions: questionsOf(draft.questions),
    ...(draft.timeout !== "" ? { timeout_seconds: Number(draft.timeout) } : {}),
  };
}

/**
 * The edits that turn `before` into the draft, one `set_actor` per field that changed (ADR 0112): the
 * questions as indented lines, the rest on one line. A default left as it was is not written out.
 */
export function decisionEdits(
  name: string,
  before: WorkflowDecisionActor,
  draft: DecisionDraft,
): WorkflowOperation[] {
  const same = (a: unknown, b: unknown) =>
    JSON.stringify(a) === JSON.stringify(b);
  const edits: WorkflowOperation[] = [];
  if (draft.role !== before.role)
    edits.push(operations.actorField(name, "role", draft.role));
  if (draft.model.trim() !== (before.model ?? DEFAULT_DECISION_MODEL))
    edits.push(operations.actorField(name, "model", draft.model.trim()));
  if (!same(draft.state, before.state))
    edits.push(operations.actorField(name, "state", draft.state));
  const questions = questionsOf(draft.questions);
  if (!same(questions, before.questions))
    edits.push(operations.actorField(name, "questions", questions));
  const timeout = draft.timeout === "" ? undefined : Number(draft.timeout);
  if (timeout !== before.timeout_seconds)
    edits.push(operations.actorField(name, "timeout_seconds", timeout ?? null));
  return edits;
}

/**
 * A decision step's fields (ADR 0121): its role, its model, what it sends, its questions and how long it
 * waits. The parent turns the draft into typed operations — a new actor, or the fields that changed.
 */
export function DecisionActorFields({
  draft,
  onChange,
}: {
  draft: DecisionDraft;
  onChange: (draft: DecisionDraft) => void;
}) {
  const { t } = useMessages();
  const [source, setSource] = useState("");
  const set = (change: Partial<DecisionDraft>) =>
    onChange({ ...draft, ...change });
  const setQuestion = (i: number, change: Partial<QuestionRow>) =>
    set({
      questions: draft.questions.map((q, j) =>
        j === i ? { ...q, ...change } : q,
      ),
    });
  const sourceValid =
    DECISION_STATE.test(source.trim()) && !draft.state.includes(source.trim());
  const addSource = (value: string) => {
    set({ state: [...draft.state, value] });
    setSource("");
  };
  return (
    <div className="space-y-2" data-testid="decision-fields">
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("workflow.decision.role")}
        </span>
        <Input
          value={draft.role}
          onChange={(e) => set({ role: e.target.value })}
        />
      </label>
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("workflow.decision.model")}
        </span>
        <Input
          value={draft.model}
          onChange={(e) => set({ model: e.target.value })}
        />
      </label>
      <fieldset className="space-y-1">
        <legend className="text-xs text-ink-muted">
          {t("workflow.decision.sends")}
        </legend>
        <ul
          className="flex flex-wrap gap-1"
          aria-label={t("workflow.decision.sources")}
        >
          {draft.state.map((s) => (
            <li
              key={s}
              className="inline-flex items-center gap-1 rounded border border-line px-1.5 py-0.5 font-mono text-xs"
            >
              {s}
              <button
                type="button"
                className="text-ink-muted hover:text-danger-text"
                aria-label={t("workflow.decision.removeSource", { source: s })}
                onClick={() =>
                  set({ state: draft.state.filter((x) => x !== s) })
                }
              >
                ×
              </button>
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap gap-1">
          {FIXED_STATE_SOURCES.filter((s) => !draft.state.includes(s)).map(
            (s) => (
              <button
                key={s}
                type="button"
                className="border border-line px-1.5 py-0.5 font-mono text-[11px] hover:border-line-strong"
                aria-label={t("workflow.decision.sendSource", { source: s })}
                onClick={() => addSource(s)}
              >
                + {s}
              </button>
            ),
          )}
        </div>
        <div className="flex items-end gap-2">
          <label className="flex-1 space-y-1">
            <span className="text-xs text-ink-muted">
              {t("workflow.decision.fieldOrOutput")}
            </span>
            <Input value={source} onChange={(e) => setSource(e.target.value)} />
          </label>
          <Button
            size="sm"
            disabled={!sourceValid}
            onClick={() => addSource(source.trim())}
          >
            {t("workflow.decision.addSource")}
          </Button>
        </div>
        {source.trim() !== "" && !DECISION_STATE.test(source.trim()) && (
          <p className="text-xs text-warn">
            {t("workflow.decision.onlySources")}
          </p>
        )}
      </fieldset>
      <fieldset className="space-y-2">
        <legend className="text-xs text-ink-muted">
          {t("workflow.decision.questions")}
        </legend>
        {draft.questions.map((q, i) => (
          <div
            key={i}
            className="space-y-1 border-l-2 border-line pl-2"
            data-testid="question-row"
          >
            <div className="grid grid-cols-[1fr_auto_auto] items-end gap-2">
              <Input
                aria-label={t("workflow.decision.questionName", { n: i + 1 })}
                value={q.name}
                onChange={(e) => setQuestion(i, { name: e.target.value })}
              />
              <Select
                aria-label={t("workflow.decision.questionType", { n: i + 1 })}
                value={q.type}
                onChange={(e) =>
                  setQuestion(i, { type: e.target.value as QuestionType })
                }
              >
                {QUESTION_TYPES.map((type) => (
                  <option key={type.value} value={type.value}>
                    {t(type.label)}
                  </option>
                ))}
              </Select>
              <button
                type="button"
                className="text-xs text-ink-muted underline hover:text-danger-text"
                aria-label={t("workflow.decision.removeQuestion", {
                  name: q.name || i + 1,
                })}
                onClick={() =>
                  set({ questions: draft.questions.filter((_, j) => j !== i) })
                }
              >
                {t("workflow.decision.remove")}
              </button>
            </div>
            <Input
              aria-label={t("workflow.decision.questionInstructions", {
                n: i + 1,
              })}
              placeholder={t("workflow.decision.questionPlaceholder")}
              value={q.instructions}
              onChange={(e) => setQuestion(i, { instructions: e.target.value })}
            />
            {q.type !== "yes_no" && (
              <Input
                aria-label={
                  q.type === "choice"
                    ? t("workflow.decision.questionOptions", { n: i + 1 })
                    : t("workflow.decision.questionLevels", { n: i + 1 })
                }
                value={q.values}
                onChange={(e) => setQuestion(i, { values: e.target.value })}
              />
            )}
            {q.name && QUESTION_NAME.test(q.name) && (
              <p className="text-xs text-ink-muted">
                {t("workflow.decision.writes")} <code>{q.name}</code>{" "}
                {t("workflow.decision.writesAnd")}{" "}
                <code>{`${q.name}${CONFIDENCE_SUFFIX}`}</code>.
              </p>
            )}
          </div>
        ))}
        <Button
          size="sm"
          disabled={draft.questions.length >= MAX_QUESTIONS}
          onClick={() =>
            set({ questions: [...draft.questions, { ...EMPTY_QUESTION }] })
          }
        >
          {t("workflow.decision.addQuestion")}
        </Button>
      </fieldset>
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("workflow.decision.timeout", {
            seconds: DEFAULT_DECISION_TIMEOUT_SECONDS,
          })}
        </span>
        <Input
          type="number"
          min={1}
          max={MAX_TIMEOUT_SECONDS}
          value={draft.timeout}
          onChange={(e) => set({ timeout: e.target.value })}
        />
      </label>
    </div>
  );
}

/** What stops the draft from being written, said under the form. */
export function DecisionProblems({ problems }: { problems: string[] }) {
  const { t } = useMessages();
  if (problems.length === 0) return null;
  return (
    <ul
      className="space-y-0.5 text-xs text-warn"
      aria-label={t("workflow.decision.stillNeeds")}
    >
      {problems.map((p) => (
        <li key={p}>{p}</li>
      ))}
    </ul>
  );
}

/** Editing a decision actor already in the workflow: only the fields that changed are written, as one gesture. */
export function EditDecisionActor({
  name,
  actor,
  apply,
  busy,
  onDone,
}: {
  name: string;
  actor: WorkflowDecisionActor;
  apply: (...ops: WorkflowOperation[]) => Promise<boolean>;
  busy: boolean;
  onDone: () => void;
}) {
  const { t } = useMessages();
  const [draft, setDraft] = useState(() => draftOf(actor));
  const problems = decisionProblems(draft, t);
  const edits = problems.length === 0 ? decisionEdits(name, actor, draft) : [];
  return (
    <form
      className="space-y-2 border-l-2 border-line pl-3"
      aria-label={t("workflow.decision.editLabel", { name })}
      onSubmit={(event) => {
        event.preventDefault();
        void apply(...edits).then((ok) => {
          if (ok) onDone();
        });
      }}
    >
      <DecisionActorFields draft={draft} onChange={setDraft} />
      <DecisionProblems problems={problems} />
      <div className="flex items-center gap-2">
        <Button size="sm" type="submit" disabled={edits.length === 0 || busy}>
          {t("workflow.decision.save")}
        </Button>
        <button type="button" className="text-xs underline" onClick={onDone}>
          {t("workflow.decision.cancel")}
        </button>
      </div>
    </form>
  );
}

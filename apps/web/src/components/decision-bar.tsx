// SPDX-License-Identifier: Apache-2.0
/** Decision bar: approve, send back, answer, do a task, from any screen. */
"use client";

import { useId, useState } from "react";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { DecisionDraft, HumanRequest } from "@/lib/types";
import { ConfirmedGesture } from "./confirmed-gesture";
import { DcoNotice } from "./dco-notice";
import { missingFields, SchemaForm, type JsonSchema } from "./schema-form";
import { cn } from "@/lib/cn";
import { Badge, Button, ErrorNote, Input, Textarea } from "./ui";

/**
 * One transition a person may take out of the waiting state (#2110, ADR 0320), as the request offers it: a
 * task's own form and attestation, or an approval's summary.
 */
type Choice = {
  transition_id: string;
  kind: string;
  title?: string | null;
  summary?: string | null;
  instructions?: string | null;
  form?: unknown;
  attest?: string | null;
  gives_up?: boolean;
};

function choicesOf(payload: Record<string, unknown> | undefined): Choice[] {
  const listed = payload?.choices;
  if (!Array.isArray(listed)) return [];
  return listed.filter(
    (choice): choice is Choice =>
      typeof choice === "object" &&
      choice !== null &&
      typeof (choice as Choice).transition_id === "string",
  );
}

/**
 * The decision bar of a request. A waiting state with several human transitions offers them all (ADR 0320):
 * the person picks one, and the bar shows that transition's own form, or its approval, and names it in the
 * decision.
 */
export function DecisionBar(props: Parameters<typeof OneDecision>[0]) {
  const { t } = useMessages();
  const choices = choicesOf(props.request?.payload);
  const [picked, setPicked] = useState(0);
  const name = useId();
  const choice =
    choices.length > 1
      ? choices[Math.min(picked, choices.length - 1)]
      : undefined;
  if (choice === undefined) return <OneDecision {...props} />;
  return (
    <div className="space-y-3">
      <fieldset className="space-y-1" data-testid="decision-choices">
        <legend className="text-xs text-ink-muted">
          {t("decision.choose")}
        </legend>
        {choices.map((option, index) => (
          <label
            key={option.transition_id}
            className="flex items-center gap-2 text-sm"
          >
            <input
              type="radio"
              name={name}
              checked={index === picked}
              onChange={() => setPicked(index)}
            />
            <span>
              {option.title || option.summary || option.transition_id}
            </span>
          </label>
        ))}
      </fieldset>
      <OneDecision
        key={choice.transition_id}
        {...props}
        kind={choice.kind === "task" ? "task" : "approval"}
        // The choice carries what its transition asks: a task's form and attestation, an approval's summary.
        request={{ ...props.request, payload: { ...choice } }}
        transitionId={choice.transition_id}
      />
    </div>
  );
}

function OneDecision({
  itemId,
  kind = "approval",
  request,
  taken,
  onDone,
  transitionId,
}: {
  itemId: string;
  kind?: string;
  /**
   * The request shown: the decision names it, so it decides THAT request and not the newest one the
   * work item holds (FON-319: an approval under a budget escalation abandoned the work item). A task
   * carries its form there and what it makes one attest.
   */
  request?: Pick<HumanRequest, "payload"> &
    Partial<Pick<HumanRequest, "id" | "certifies_merge">>;
  /**
   * A client's draft the person took (ADR 0163): it fills the form, never decides. Remount the bar (a new
   * `key`) to take it again.
   */
  taken?: DecisionDraft | null;
  onDone?: () => void;
  /** The transition the person picked among those the request offers (ADR 0320): the decision names it. */
  transitionId?: string;
}) {
  const { t } = useMessages();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [answer, setAnswer] = useState(taken?.answer ?? taken?.reason ?? "");
  // Approving a merge certifies it under the DCO (ADR TRANIBOR-3): without a declared identity it stays closed.
  const [noIdentity, setNoIdentity] = useState(false);
  const certifies = Boolean(request?.certifies_merge);

  // Approve ends the work item without its result (#2401: "Approve the move to Abandoned?"): that
  // gesture comes last, in the danger tone, and is confirmed; sending back comes first.
  // What the agent offers for its one question: a click fills the answer, which the person still sends.
  const options = Array.isArray(request?.payload?.options)
    ? request.payload.options.map(String)
    : [];
  // The option the agent would pick, and why (LEARNING-49): marked among the others, its reason beside it.
  // Never one without the other: an unexplained pick is not shown as a recommendation.
  const reason =
    typeof request?.payload?.reason === "string" && request.payload.reason.trim()
      ? request.payload.reason
      : null;
  const recommended =
    reason &&
    typeof request?.payload?.recommended === "string" &&
    options.includes(request.payload.recommended)
      ? request.payload.recommended
      : null;
  const givesUp = kind === "approval" && request?.payload?.gives_up === true;
  // The step whose failure parked the work item, when the abandon step says so (LEARNING-53): sending it
  // back replays that step, and the card says why the work item waits before offering to abandon it.
  const parked = givesUp ? parkedOf(request?.payload?.parked) : null;

  function decide(decision: "approve" | "reject" | "answer") {
    return api.decide(itemId, {
      ...(request?.id ? { request_id: request.id } : {}),
      kind: decision,
      ...(decision === "approve" && transitionId
        ? { transition_id: transitionId }
        : {}),
      ...(decision === "answer" ? { answer } : {}),
      // A replayed step reads the reason as a person's note: none is invented when nothing was typed.
      ...(decision === "reject"
        ? parked
          ? answer.trim()
            ? { reason: answer.trim() }
            : {}
          : { reason: answer || "sent back" }
        : {}),
    });
  }

  async function send(decision: "approve" | "reject" | "answer") {
    setBusy(true);
    setError(null);
    try {
      await decide(decision);
      onDone?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "decision refused");
    } finally {
      setBusy(false);
    }
  }

  if (kind === "task") {
    return (
      <TaskForm
        itemId={itemId}
        requestId={request?.id}
        payload={request?.payload ?? {}}
        taken={taken}
        onDone={onDone}
        transitionId={transitionId}
        certifies={certifies}
      />
    );
  }

  return (
    <div className="flex flex-wrap items-end gap-2">
      {taken && <TakenNote draft={taken} />}
      {certifies && kind !== "question" && !givesUp && (
        <DcoNotice onBlocked={setNoIdentity} />
      )}
      {kind === "question" ? (
        <>
          {options.length > 0 && (
            <AnswerOptions
              options={options}
              recommended={recommended}
              reason={reason}
              chosen={answer}
              disabled={busy}
              onChoose={setAnswer}
            />
          )}
          <label className="flex min-w-0 flex-1 basis-64 flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("decision.answerLabel")}
            </span>
            <Textarea
              value={answer}
              onChange={(event) => setAnswer(event.target.value)}
              placeholder={t("decision.answerPlaceholder")}
            />
          </label>
          <Button
            tone="primary"
            disabled={busy || !answer}
            onClick={() => send("answer")}
          >
            {t("decision.answer")}
          </Button>
        </>
      ) : givesUp ? (
        <>
          {parked && <ParkedNote parked={parked} />}
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t(parked ? "decision.replayReason" : "decision.sendBackReason")}
            </span>
            <Input
              value={answer}
              onChange={(event) => setAnswer(event.target.value)}
              placeholder={t(
                parked
                  ? "decision.replayPlaceholder"
                  : "decision.sendBackPlaceholder",
              )}
              className="w-auto min-w-48"
            />
          </label>
          <Button tone="primary" disabled={busy} onClick={() => send("reject")}>
            {t(parked ? "decision.replayStage" : "decision.sendBack")}
          </Button>
          <span data-testid="approve-gives-up">
            <ConfirmedGesture
              tonDuBouton="danger"
              ton="danger"
              disabled={busy}
              question={t("decision.giveUpQuestion")}
              confirmer={t("decision.giveUp")}
              action={() => decide("approve")}
              onDone={onDone}
            >
              {t("decision.giveUp")}
            </ConfirmedGesture>
          </span>
        </>
      ) : (
        <>
          <Button
            tone="primary"
            disabled={busy || (certifies && noIdentity)}
            onClick={() => send("approve")}
          >
            {t("decision.approve")}
          </Button>
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("decision.sendBackReason")}
            </span>
            <Input
              value={answer}
              onChange={(event) => setAnswer(event.target.value)}
              placeholder={t("decision.sendBackPlaceholder")}
              className="w-auto min-w-48"
            />
          </label>
          <Button tone="danger" disabled={busy} onClick={() => send("reject")}>
            {t("decision.sendBack")}
          </Button>
        </>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

/**
 * A task (S20-06): what has to be done, the form whose values become fields of the
 * ticket, starting from the values those fields already hold (ADR 0308 §7), and the sentence to attest, word for
 * word. "done" stays closed while a required field is missing
 * or the attestation is not ticked; the API remains the judge, and says so if it refuses.
 */
function TaskForm({
  itemId,
  requestId,
  payload,
  taken,
  onDone,
  transitionId,
  certifies = false,
}: {
  certifies?: boolean;
  itemId: string;
  requestId?: string;
  payload: Record<string, unknown>;
  taken?: DecisionDraft | null;
  onDone?: () => void;
  transitionId?: string;
}) {
  const { t } = useMessages();
  const base = useId();
  const formulaire = (payload.form ?? {}) as JsonSchema;
  const attest = typeof payload.attest === "string" ? payload.attest : null;
  const instructions =
    typeof payload.instructions === "string" ? payload.instructions : null;
  // The form starts from the work item's fields of the same name (ADR 0308 §7): a proof an executor wrote on
  // the work item is there, and the person reads it, may change it, and approves. A client's draft the person
  // took goes over them.
  const [valeurs, setValeurs] = useState<Record<string, unknown>>(() => ({
    ...startingValues(payload.defaults),
    ...(taken?.values ?? {}),
  }));
  // A draft never attests: the person ticks it themselves (ADR 0163 §4).
  const [atteste, setAtteste] = useState(false);
  const [motif, setMotif] = useState(
    taken?.kind === "reject" ? (taken.reason ?? "") : "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const manquants = missingFields(formulaire, valeurs);
  const [noIdentity, setNoIdentity] = useState(false);

  async function send(body: Record<string, unknown>) {
    setBusy(true);
    setError(null);
    try {
      await api.decide(itemId, {
        ...(requestId ? { request_id: requestId } : {}),
        ...body,
      });
      onDone?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "task refused");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      {taken && <TakenNote draft={taken} />}
      {instructions && <p className="text-sm">{instructions}</p>}
      {certifies && <DcoNotice onBlocked={setNoIdentity} />}
      <SchemaForm
        schema={formulaire}
        value={valeurs}
        onChange={setValeurs}
        disabled={busy}
      />
      {attest && (
        <label
          htmlFor={`${base}-atteste`}
          className="flex items-start gap-2 text-sm"
        >
          <input
            id={`${base}-atteste`}
            type="checkbox"
            checked={atteste}
            onChange={(event) => setAtteste(event.target.checked)}
            disabled={busy}
          />
          <span>{t("decision.attest", { text: attest })}</span>
        </label>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          tone="primary"
          disabled={
            busy ||
            manquants.length > 0 ||
            (attest !== null && !atteste) ||
            (certifies && noIdentity)
          }
          onClick={() =>
            send({
              kind: "complete",
              ...(transitionId ? { transition_id: transitionId } : {}),
              values: valeurs,
              attested: atteste,
            })
          }
        >
          {t("decision.done")}
        </Button>
        <Input
          aria-label={t("decision.cannotReason")}
          value={motif}
          onChange={(event) => setMotif(event.target.value)}
          placeholder={t("decision.cannotReason")}
          className="w-auto min-w-48"
        />
        <Button
          tone="danger"
          disabled={busy || !motif}
          onClick={() => send({ kind: "reject", reason: motif })}
        >
          {t("decision.cannotDo")}
        </Button>
      </div>
      {manquants.length > 0 && (
        <p className="text-xs text-ink-muted">
          {t("decision.toFill", { fields: manquants.join(", ") })}
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

/**
 * The options an agent offers for its question, one per line: a long option wraps inside the card instead of
 * running out of it (LEARNING-49's second option crossed into the next column). A click fills the answer,
 * which the person still sends. The recommended option carries its mark and, under it, why the agent
 * picks it; without a reason the platform marks nothing (the contract refuses one without the other).
 */
function AnswerOptions({
  options,
  recommended,
  reason,
  chosen,
  disabled,
  onChoose,
}: {
  options: string[];
  recommended: string | null;
  reason: string | null;
  chosen: string;
  disabled: boolean;
  onChoose: (option: string) => void;
}) {
  const { t } = useMessages();
  const reasonId = useId();
  return (
    <ul className="basis-full space-y-2" data-testid="answer-options">
      {options.map((option) => {
        const isRecommended = option === recommended;
        const isChosen = option === chosen;
        return (
          <li key={option}>
            <button
              type="button"
              disabled={disabled}
              aria-pressed={isChosen}
              aria-describedby={isRecommended && reason ? reasonId : undefined}
              data-recommended={isRecommended || undefined}
              onClick={() => onChoose(option)}
              className={cn(
                "flex w-full items-start gap-3 rounded border px-3 py-2 text-left text-sm break-words whitespace-normal",
                "transition-colors duration-200 ease-standard pointer-coarse:min-h-11",
                "disabled:cursor-not-allowed disabled:opacity-40",
                isChosen
                  ? "border-primary bg-primary-subtle text-ink"
                  : isRecommended
                    ? "border-primary-line bg-raised text-ink hover:bg-surface-muted"
                    : "border-line-strong bg-raised text-ink hover:bg-surface-muted",
              )}
            >
              <span className="min-w-0 flex-1">{option}</span>
              {isRecommended && (
                <Badge tone="accent" className="mt-0.5 shrink-0">
                  {t("decision.recommended")}
                </Badge>
              )}
            </button>
            {isRecommended && reason && (
              <p
                id={reasonId}
                className="mt-1 border-l-2 border-primary-line pl-3 text-xs text-ink-muted"
                data-testid="recommendation-reason"
              >
                <span className="font-medium text-ink">
                  {t("decision.recommendedWhy")}
                </span>{" "}
                {reason}
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** The values a task's form starts from, as the API serves them in its payload (`defaults`): an object, or nothing. */
export function startingValues(defaults: unknown): Record<string, unknown> {
  return defaults !== null && typeof defaults === "object" && !Array.isArray(defaults)
    ? (defaults as Record<string, unknown>)
    : {};
}

/** What the person took from a client's draft: the form is filled, the decision is still theirs to press. */
/** What the abandon step of a parked work item says of the step that parked it (`payload.parked`). */
type Parked = { stage: string; summary: string };

function parkedOf(value: unknown): Parked | null {
  if (!value || typeof value !== "object") return null;
  const raw = value as Record<string, unknown>;
  const stage = typeof raw.stage === "string" ? raw.stage.trim() : "";
  if (!stage) return null;
  const summary =
    typeof raw.summary === "string" && raw.summary.trim()
      ? raw.summary.trim()
      : typeof raw.reason === "string"
        ? raw.reason.trim()
        : "";
  return { stage, summary };
}

function ParkedNote({ parked }: { parked: Parked }) {
  const { t } = useMessages();
  return (
    <div
      data-testid="parked-why"
      className="basis-full space-y-1 text-sm"
    >
      <p>{t("decision.parkedWhy", { stage: parked.stage })}</p>
      {parked.summary && (
        <p className="text-ink-muted">
          <span className="font-medium">{t("decision.parkedFailure")}</span>{" "}
          <span className="whitespace-pre-wrap break-words font-mono text-xs">
            {parked.summary}
          </span>
        </p>
      )}
    </div>
  );
}

function TakenNote({ draft }: { draft: DecisionDraft }) {
  const { t } = useMessages();
  return (
    <p className="basis-full text-xs text-ink-muted" data-testid="draft-taken">
      {t("decision.draftTaken", { kind: draft.kind })}
    </p>
  );
}

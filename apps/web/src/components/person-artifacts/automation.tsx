// SPDX-License-Identifier: Apache-2.0
"use client";

import type {
  ArtifactRecipe,
  ArtifactRecipeReach,
  ArtifactRecipeRevision,
  ArtifactSchedule,
  AutomationRun,
  AutomationRunCall,
  WriteBatch,
  WriteBatchLine,
} from "@tranibor/contracts/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Badge, Button, LEGENDE, Select, type Tone } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { agreementAsked, assistantsApi, automationConsentOutcome, offlineConsentUrl } from "@/lib/assistants-api";
import { SchedulePicker } from "@/components/schedule/schedule-picker";
import { fullDate, shortDate } from "@/lib/format";
import { delegationKey, ReadsInYourName } from "./automation-delegation";
import { Refusal } from "./refusal";
import { ScheduleRefused, useRefusedReads } from "./schedule-refused";
import { ScheduleSuspended } from "./schedule-suspended";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { browserTimezone, DEFAULT_CRON, describeSchedule, runDate } from "@/lib/schedule";

export { DEFAULT_CRON };

const recipeKey = (artifact: string) => ["artifact-recipe", artifact];
const scheduleKey = (artifact: string) => ["artifact-schedule", artifact];
const runsKey = (artifact: string) => ["artifact-runs", artifact];

/** The revision a version belongs to: the versions in a row one script made. */
export function revisionOf(recipe: ArtifactRecipe, version: number | null | undefined): ArtifactRecipeRevision | undefined {
  if (version == null) return undefined;
  return recipe.revisions.find((r) => r.version <= version && version <= r.last_version);
}

/** Whether the revision names a read a scheduled run cannot make (S108-02): the schedule does not move to it. */
function offSchedule(revision: ArtifactRecipeRevision): boolean {
  return revision.tools.some((tool) => tool.on_schedule === "not_on_schedule");
}

/** Whether a refusal asks for a recent sign-in: the console has already sent the person through it (`lib/api`). */
function asksToSignInAgain(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 401) return false;
  const first = (error.problem.errors ?? [])[0] as { error?: string } | undefined;
  return first?.error === "step_up_required";
}

/**
 * The console's page of an automation (S102-06, ADR 0334 §1, §3, §4, §6), under the artifact its recipe makes: an
 * automation is a recipe that names tools, and every recipe gets the same controls. Its owner runs it now (the newest
 * revision, or an earlier one, which is then current again), sets its schedule on a revision and moves it to another,
 * reads its revisions, what a scheduled run reaches operation by operation (the server's sentence: the console decides
 * nothing of it), and its last batch of writes line by line, which they confirm or refuse. Confirming needs a recent
 * sign-in: the console goes through it and comes back here, as for a decision. Sentences only, never raw JSON. An
 * artifact without a recipe draws nothing. Its parameters are the form beside it (`RecipeParams`). Its runs (S102-08,
 * ADR 0334 §9) are listed under it; `run` opens one, as its owner's notice of it does. While the organisation's
 * `automations` is off (S102-10), an automation's page says so instead of offering to run or schedule it.
 */
export function Automation({ artifact, run }: { artifact: string; run?: string }) {
  const read = useQuery({ queryKey: recipeKey(artifact), queryFn: () => assistantsApi.artifactRecipe(artifact), retry: false });
  // Nothing to draw without a recipe: a refusal (404, 409 `no_recipe`) or an answer that is not one.
  if (!Array.isArray(read.data?.revisions) || read.data.revisions.length === 0) return null;
  return <AutomationOf artifact={artifact} recipe={read.data} run={run} />;
}

function AutomationOf({ artifact, recipe, run }: { artifact: string; recipe: ArtifactRecipe; run?: string }) {
  const { t } = useMessages();
  const current = revisionOf(recipe, recipe.current_version) ?? recipe.revisions[0];
  const isAutomation = recipe.revisions.some((r) => r.tools.length > 0);
  const title = isAutomation ? t("shell.automation.title") : t("shell.automation.recipeTitle");
  // The organisation's `automations` is off (S102-10, ADR 0334 §8): a recipe that calls connectors is neither run nor
  // scheduled, so the page says so instead of offering it. A recipe without tools keeps its controls.
  const locked = isAutomation && recipe.automations !== "on";
  return (
    <section aria-label={title} data-testid="automation" className="space-y-5 rounded-md border border-line bg-surface p-4">
      <div className="space-y-1">
        <h2 className="text-sm font-semibold text-ink">{title}</h2>
        <p className="text-xs text-ink-muted">{t(isAutomation ? "shell.automation.lead" : "shell.automation.recipeLead")}</p>
      </div>
      {locked ? (
        <p role="status" className="text-sm text-ink-muted" data-testid="automation-off">
          {t("shell.automation.off")}
        </p>
      ) : (
        <>
          <RunNow artifact={artifact} />
          <ScheduleOf artifact={artifact} recipe={recipe} />
        </>
      )}
      {current && current.tools.length > 0 && <Reaches artifact={artifact} recipe={recipe} />}
      {isAutomation && !locked && <ReadsInYourName artifact={artifact} />}
      <Revisions artifact={artifact} recipe={recipe} locked={locked} />
      {recipe.last_batch_id && <LastBatch id={recipe.last_batch_id} />}
      <Runs artifact={artifact} opened={run} locked={locked} />
    </section>
  );
}

function RunNow({ artifact }: { artifact: string }) {
  const { t } = useMessages();
  const run = useMutation({ mutationFn: () => assistantsApi.makeArtifactAgain(artifact) });
  return (
    <div className="space-y-1" data-testid="automation-run">
      <Button tone="accent" size="sm" disabled={run.isPending} onClick={() => run.mutate()}>
        {t("shell.automation.runNow")}
      </Button>
      {run.data && <p className="text-xs text-ink-muted">{t("shell.automation.started", { key: run.data.key })}</p>}
      {run.error && (
        <Refusal error={run.error} />
      )}
    </div>
  );
}

/** The revision's label: its versions and when its script was first run. */
function revisionLabel(t: (key: MessageKey, values?: Record<string, string | number>) => string, revision: ArtifactRecipeRevision): string {
  return revision.version === revision.last_version
    ? t("shell.automation.revision.one", { n: revision.version, date: shortDate(revision.made_at) })
    : t("shell.automation.revision.many", { first: revision.version, last: revision.last_version, date: shortDate(revision.made_at) });
}

/** The artifact's schedule, `null` when it has none (the API's 404). */
function useSchedule(artifact: string) {
  return useQuery({
    queryKey: scheduleKey(artifact),
    queryFn: async (): Promise<ArtifactSchedule | null> => {
      try {
        return await assistantsApi.artifactSchedule(artifact);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    retry: false,
  });
}

function ScheduleOf({ artifact, recipe }: { artifact: string; recipe: ArtifactRecipe }) {
  const client = useQueryClient();
  const read = useSchedule(artifact);
  if (read.isPending) return null;
  return <ScheduleForm key={read.data?.updated_at ?? "none"} artifact={artifact} recipe={recipe} schedule={read.data ?? null} onDone={() => Promise.all([client.invalidateQueries({ queryKey: recipeKey(artifact) }), client.invalidateQueries({ queryKey: delegationKey(artifact) })])} />;
}

function ScheduleForm({ artifact, recipe, schedule, onDone }: { artifact: string; recipe: ArtifactRecipe; schedule: ArtifactSchedule | null; onDone: () => unknown }) {
  const { t, locale } = useMessages();
  const client = useQueryClient();
  const scheduled = revisionOf(recipe, schedule?.version ?? recipe.scheduled_version);
  // Chosen as a sentence (ADR 0338 §3), in the person's own time zone until they pick another.
  const [when, setWhen] = useState({ cron: schedule?.cron ?? DEFAULT_CRON, timezone: schedule?.timezone ?? browserTimezone() });
  const { cron, timezone } = when;
  // S102-26: "latest" follows the newest revision a make writes, each run.
  const [version, setVersion] = useState<number | typeof LATEST>(
    schedule?.follows_latest ? LATEST : ((scheduled ?? recipe.revisions[0])?.last_version ?? recipe.current_version),
  );
  const which = (wanted: number | typeof LATEST) => (wanted === LATEST ? { follow_latest: true } : { version: wanted, follow_latest: false });
  const saved = (answer: ArtifactSchedule) => {
    client.setQueryData(scheduleKey(artifact), answer);
    void onDone();
  };
  const save = useMutation({
    mutationFn: () => assistantsApi.setArtifactSchedule(artifact, { cron, timezone, enabled: true, ...which(version) }),
    onSuccess: saved,
  });
  // The form's revision is one the owner's agreement does not cover (409 `agreement_required`): agree, then save.
  const asked = agreementAsked(save.error);
  const agreeThenSave = useAgreeThenSchedule(
    artifact,
    (wanted) =>
      assistantsApi.setArtifactSchedule(artifact, { cron: wanted.cron ?? cron, timezone: wanted.timezone ?? timezone, enabled: true, ...which(wanted.latest ? LATEST : wanted.version) }),
    saved,
  );
  const remove = useMutation({
    mutationFn: () => assistantsApi.deleteArtifactSchedule(artifact),
    onSuccess: () => {
      client.setQueryData(scheduleKey(artifact), null);
      void onDone();
    },
  });
  // S108-02: a revision with a read a scheduled run cannot make is not scheduled; a run by hand makes it.
  const refused = useRefusedReads(artifact, version === LATEST ? recipe.current_version : version);
  const failed = agreeThenSave.error ?? (asked ? null : save.error) ?? remove.error;
  return (
    <div className="space-y-2" data-testid="automation-schedule">
      <h3 className={LEGENDE}>{t("shell.automation.schedule.title")}</h3>
      {schedule?.suspended ? (
        <ScheduleSuspended schedule={schedule} />
      ) : schedule ? (
        <p className="text-sm text-ink" data-testid="automation-schedule-state">
          {schedule.enabled && schedule.next_run_at
            ? t("shell.automation.schedule.next", {
                schedule: describeSchedule(schedule.cron, schedule.timezone, locale).sentence,
                when: runDate(schedule.next_run_at, schedule.timezone, locale),
              })
            : t("shell.automation.schedule.off", { schedule: describeSchedule(schedule.cron, schedule.timezone, locale).sentence })}{" "}
          {schedule.follows_latest
            ? t("shell.automation.schedule.runsLatest")
            : scheduled && t("shell.automation.schedule.runs", { revision: revisionLabel(t, scheduled) })}
        </p>
      ) : (
        <p className="text-sm text-ink-muted">{t("shell.automation.schedule.none")}</p>
      )}
      {schedule?.stopped && (
        <p role="status" className="text-xs text-danger-text">
          {t("shell.automation.schedule.stopped", { why: schedule.stopped })}
        </p>
      )}
      {schedule?.last_refusal && <p className="text-xs text-ink-muted">{t("shell.automation.schedule.skipped", { why: schedule.last_refusal })}</p>}
      {schedule && !schedule.suspended && <Rehearse artifact={artifact} />}
      <SchedulePicker value={when} onChange={setWhen} />
      <div className="grid gap-2 sm:grid-cols-3">
        <label className="space-y-1 text-xs text-ink-muted">
          <span>{t("shell.automation.schedule.revision")}</span>
          <Select value={String(version)} onChange={(event) => setVersion(event.target.value === LATEST ? LATEST : Number(event.target.value))}>
            <option value={LATEST}>{t("shell.automation.schedule.latest")}</option>
            {recipe.revisions.map((revision) => (
              <option key={revision.version} value={revision.last_version}>
                {revisionLabel(t, revision)}
              </option>
            ))}
          </Select>
        </label>
      </div>
      <p className="text-xs text-ink-muted">{t(version === LATEST ? "shell.automation.schedule.hintLatest" : "shell.automation.schedule.hint")}</p>
      <ScheduleRefused id="schedule-refused" reads={refused} />
      {asked && <AgreeFirst asked={asked} pending={agreeThenSave.isPending} onAgree={() => agreeThenSave.mutate({ ...asked, cron, timezone, latest: version === LATEST })} />}
      {failed && (
        <Refusal error={failed} />
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" disabled={save.isPending || refused.length > 0 || Boolean(schedule?.suspended)} aria-describedby={refused.length > 0 ? "schedule-refused" : undefined} onClick={() => save.mutate()}>
          {schedule ? t("shell.automation.schedule.save") : t("shell.automation.schedule.set")}
        </Button>
        {schedule && (
          <Button size="sm" disabled={remove.isPending || Boolean(schedule.suspended)} onClick={() => remove.mutate()}>
            {t("shell.automation.schedule.remove")}
          </Button>
        )}
      </div>
    </div>
  );
}

/**
 * Tests the schedule now (S102-27, ADR 0338 §2): the run its next window would start, by the same path, under the
 * owner's agreement to its reads rather than their session, so that its success proves the window's. The schedule is
 * left as it was, whatever the answer; its run is listed below as a test of the scheduled run.
 */
function Rehearse({ artifact }: { artifact: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const rehearse = useMutation({
    mutationFn: () => assistantsApi.rehearseArtifactSchedule(artifact),
    onSuccess: () => void client.invalidateQueries({ queryKey: runsKey(artifact) }),
  });
  return (
    <div className="space-y-1" data-testid="automation-rehearse">
      <Button size="sm" disabled={rehearse.isPending} onClick={() => rehearse.mutate()}>
        {rehearse.isPending ? t("shell.automation.schedule.rehearsing") : t("shell.automation.schedule.rehearse")}
      </Button>
      <p className="text-xs text-ink-muted">{t("shell.automation.schedule.rehearseHint")}</p>
      {rehearse.data && (
        <p role="status" className="text-xs text-ink-muted" data-testid="automation-rehearsed">
          {t("shell.automation.schedule.rehearsed", { key: rehearse.data.key })}{" "}
          <Link className="underline" href={`/artifacts/${encodeURIComponent(artifact)}/runs/${encodeURIComponent(rehearse.data.work_item_id)}`}>
            {t("shell.automation.schedule.rehearsalRun")}
          </Link>
        </p>
      )}
      {rehearse.error && (
        <>
          <Refusal error={rehearse.error} testId="automation-rehearse-refused" />
          <p className="text-xs text-ink-muted">{t("shell.automation.schedule.rehearsalLeft")}</p>
        </>
      )}
    </div>
  );
}

const REACH_TONES: Record<ArtifactRecipeReach["on_schedule"], Tone> = { reaches: "ok", proposes: "accent", needs_you: "warn", not_offered: "danger", not_on_schedule: "warn" };

/** What a scheduled run does with each operation of the revision the schedule runs (the newest without one). */
function Reaches({ artifact, recipe }: { artifact: string; recipe: ArtifactRecipe }) {
  const { t } = useMessages();
  const revision = revisionOf(recipe, recipe.scheduled_version ?? recipe.current_version) ?? recipe.revisions[0];
  if (!revision) return null;
  return (
    <div className="space-y-2" data-testid="automation-reach" data-artifact={artifact}>
      <h3 className={LEGENDE}>{t("shell.automation.reach.title", { revision: revisionLabel(t, revision) })}</h3>
      <ul className="space-y-1.5">
        {revision.tools.map((tool) => (
          <li key={`${tool.connector}/${tool.operation}`} className="flex flex-wrap items-baseline gap-2 text-sm" data-testid={`reach-${tool.connector}-${tool.operation}`}>
            <Badge tone={REACH_TONES[tool.on_schedule]}>{t(`shell.automation.reach.${tool.on_schedule}`)}</Badge>
            <span className="font-medium text-ink" data-verbatim>
              {t("shell.automation.reach.operation", { operation: tool.operation, connector: tool.connector })}
            </span>
            <span className="text-xs text-ink-muted">{tool.sentence}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * The revision the schedule moves to once its owner is back from agreeing at the identity provider: a revision that reads
 * more in their name than they agreed to asks for a new agreement (ADR 0338 §2 as amended, S102-25), so moving the
 * schedule may go through the provider, and the move it was for is kept across that round trip in the tab's own storage.
 */
const moveAfterAgreementKey = (artifact: string) => `tranibor.move-after-agreement.${artifact}`;

/** A schedule set once its owner agreed: the revision, and when it runs when the form chose it (else the schedule's). */
type ScheduleAfterAgreement = { version: number; cron?: string; timezone?: string; latest?: boolean };

/** The schedule form's choice of following the newest revision (S102-26). */
const LATEST = "latest";

function rememberMoveAfterAgreement(artifact: string, wanted: ScheduleAfterAgreement) {
  try {
    window.sessionStorage.setItem(moveAfterAgreementKey(artifact), JSON.stringify(wanted));
  } catch {
    // Without storage the person moves the schedule again on their return: nothing is lost.
  }
}

/** The move waiting for this return from the provider, and whether the provider said they agreed. */
function moveAfterAgreement(search: string, artifact: string): (ScheduleAfterAgreement & { agreed: boolean }) | null {
  let kept: unknown = null;
  try {
    const raw = window.sessionStorage.getItem(moveAfterAgreementKey(artifact));
    kept = raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
  const outcome = automationConsentOutcome(search, artifact);
  const one = (typeof kept === "number" ? { version: kept } : kept) as Partial<ScheduleAfterAgreement> | null;
  if (!one || !outcome || typeof one.version !== "number" || !Number.isInteger(one.version) || one.version < 1) return null;
  return {
    version: one.version,
    cron: typeof one.cron === "string" ? one.cron : undefined,
    timezone: typeof one.timezone === "string" ? one.timezone : undefined,
    latest: one.latest === true,
    agreed: outcome.agreed,
  };
}

function forgetMoveAfterAgreement(artifact: string) {
  try {
    window.sessionStorage.removeItem(moveAfterAgreementKey(artifact));
  } catch {
    // Nothing kept.
  }
}

/**
 * Setting or moving the schedule refused 409 `agreement_required` (ADR 0338 §2): under it, which reads the revision
 * makes in the person's name, and the gesture that agrees to that revision's exact list and then sets the schedule, also
 * on the way back from the identity provider when agreeing goes through it (`Revisions` makes that last step).
 */
function useAgreeThenSchedule(artifact: string, schedule: (wanted: ScheduleAfterAgreement) => Promise<ArtifactSchedule>, onScheduled: (answer: ArtifactSchedule) => void) {
  return useMutation({
    mutationFn: async (wanted: ScheduleAfterAgreement & { agree_to: string[] }): Promise<ArtifactSchedule | null> => {
      try {
        await assistantsApi.agreeArtifactDelegation(artifact, { version: wanted.version, agree_to: wanted.agree_to });
      } catch (cause) {
        const consent = offlineConsentUrl(cause);
        if (!consent) throw cause;
        rememberMoveAfterAgreement(artifact, { version: wanted.version, cron: wanted.cron, timezone: wanted.timezone, latest: wanted.latest });
        window.location.assign(consent);
        return null;
      }
      return schedule(wanted);
    },
    onSuccess: (answer) => {
      if (answer) onScheduled(answer);
    },
  });
}

function AgreeFirst({ asked, pending, onAgree }: { asked: { version: number; agree_to: string[] }; pending: boolean; onAgree: () => void }) {
  const { t } = useMessages();
  return (
    <div className="space-y-2" data-testid="move-needs-agreement">
      <p role="status" className="text-xs text-ink-muted">
        {t("shell.automation.revisions.agreeFirst", { version: asked.version, reads: asked.agree_to.join(", ") })}
      </p>
      <Button size="sm" tone="accent" disabled={pending} onClick={onAgree}>
        {t("shell.automation.revisions.agreeAndMove", { version: asked.version })}
      </Button>
    </div>
  );
}

function Revisions({ artifact, recipe, locked }: { artifact: string; recipe: ArtifactRecipe; locked: boolean }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const current = revisionOf(recipe, recipe.current_version);
  const scheduled = revisionOf(recipe, recipe.scheduled_version);
  const scheduleRead = useSchedule(artifact);
  const schedule = scheduleRead.data ?? null;
  const run = useMutation({ mutationFn: (version: number) => assistantsApi.makeArtifactAgain(artifact, { version }) });
  const moveTo = (wanted: ScheduleAfterAgreement) =>
    assistantsApi.setArtifactSchedule(artifact, {
      cron: wanted.cron ?? schedule?.cron ?? DEFAULT_CRON,
      timezone: wanted.timezone ?? schedule?.timezone ?? "UTC",
      enabled: true,
      ...(wanted.latest ? { follow_latest: true } : { version: wanted.version, follow_latest: false }),
    });
  const moved = (answer: ArtifactSchedule) => {
    client.setQueryData(scheduleKey(artifact), answer);
    void client.invalidateQueries({ queryKey: recipeKey(artifact) });
    void client.invalidateQueries({ queryKey: delegationKey(artifact) });
  };
  const move = useMutation({ mutationFn: (version: number) => moveTo({ version }), onSuccess: moved });
  // Moved to a revision whose reads in the owner's name their agreement does not cover (409 `agreement_required`).
  const asked = agreementAsked(move.error);
  const agreeThenMove = useAgreeThenSchedule(artifact, moveTo, (answer) => {
    moved(answer);
    move.reset();
  });
  // Back from the provider: the schedule it was for, set once the schedule is read, only when they agreed there.
  const [resume] = useState(() => (typeof window === "undefined" ? null : moveAfterAgreement(window.location.search, artifact)));
  const resumed = useRef(false);
  const resumeMove = useMutation({ mutationFn: moveTo, onSuccess: moved });
  useEffect(() => {
    if (!resume || resumed.current || !scheduleRead.isSuccess) return;
    resumed.current = true;
    forgetMoveAfterAgreement(artifact);
    if (resume.agreed) resumeMove.mutate(resume);
  }, [artifact, resume, resumeMove, scheduleRead.isSuccess]);
  const failed = run.error ?? agreeThenMove.error ?? resumeMove.error ?? (asked ? null : move.error);
  return (
    <div className="space-y-2" data-testid="automation-revisions">
      <h3 className={LEGENDE}>{t("shell.automation.revisions.title")}</h3>
      <ol className="space-y-2">
        {recipe.revisions.map((revision) => (
          <li key={revision.version} className="space-y-1 rounded border border-line p-2" data-testid={`revision-${revision.version}`}>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-medium text-ink">{revisionLabel(t, revision)}</span>
              {revision === current && <Badge tone="ok">{t("shell.automation.revisions.current")}</Badge>}
              {revision === scheduled && <Badge tone="accent">{t("shell.automation.revisions.scheduled")}</Badge>}
            </div>
            <p className="text-xs text-ink-muted" data-verbatim>
              {revision.question}
            </p>
            {!locked && (
            <div className="flex flex-wrap gap-2">
              {revision !== current && (
                <Button size="sm" disabled={run.isPending} onClick={() => run.mutate(revision.last_version)}>
                  {t("shell.automation.revisions.runThis")}
                </Button>
              )}
              {schedule && revision !== scheduled && (
                <Button size="sm" disabled={move.isPending || agreeThenMove.isPending || offSchedule(revision) || Boolean(schedule.suspended)} aria-describedby={offSchedule(revision) ? `off-schedule-${revision.version}` : undefined} onClick={() => move.mutate(revision.last_version)}>
                  {t("shell.automation.revisions.moveHere")}
                </Button>
              )}
            </div>
            )}
            {!locked && schedule && revision !== scheduled && offSchedule(revision) && (
              <p id={`off-schedule-${revision.version}`} className="text-xs text-ink-muted">
                {t("shell.automation.offSchedule.revision")}
              </p>
            )}
            {!locked && asked && revision.version <= asked.version && asked.version <= revision.last_version && (
              <AgreeFirst asked={asked} pending={agreeThenMove.isPending} onAgree={() => agreeThenMove.mutate({ ...asked, version: asked.version })} />
            )}
          </li>
        ))}
      </ol>
      {run.data && <p className="text-xs text-ink-muted">{t("shell.automation.startedEarlier", { key: run.data.key })}</p>}
      {failed && (
        <Refusal error={failed} />
      )}
    </div>
  );
}

const BATCH_TONES: Record<WriteBatch["state"], Tone> = { waiting: "waiting", confirmed: "ok", refused: "neutral", expired: "neutral", void: "neutral" };

/** One line's outcome, in a sentence: what became of the write, and the server's own words when it gave some. */
function lineSentence(t: (key: MessageKey, values?: Record<string, string | number>) => string, line: WriteBatchLine): string {
  const outcome = t(`shell.automation.batch.outcome.${line.outcome}`);
  return line.sentence ? `${outcome} ${line.sentence}` : outcome;
}

/** The last batch of writes, line by line, and the owner's gesture on it while it waits. */
export function LastBatch({ id }: { id: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const read = useQuery({ queryKey: ["write-batch", id], queryFn: () => assistantsApi.writeBatch(id), retry: false });
  const decide = useMutation({
    mutationFn: (how: "confirm" | "refuse") => (how === "confirm" ? assistantsApi.confirmWriteBatch(id) : assistantsApi.refuseWriteBatch(id)),
    onSuccess: (answer) => client.setQueryData(["write-batch", id], answer),
  });
  const batch = read.data;
  if (!batch) return null;
  return (
    <div className="space-y-2" data-testid="automation-batch">
      <h3 className={LEGENDE}>{t("shell.automation.batch.title")}</h3>
      <p className="flex flex-wrap items-center gap-2 text-sm text-ink">
        <Badge tone={BATCH_TONES[batch.state]}>{t(`shell.automation.batch.state.${batch.state}`)}</Badge>
        {batch.state === "waiting" && batch.expires_at
          ? t("shell.automation.batch.waiting", { n: batch.lines.length, when: fullDate(batch.expires_at) })
          : t("shell.automation.batch.lines", { n: batch.lines.length })}
      </p>
      {batch.reason && <p className="text-xs text-ink-muted">{batch.reason}</p>}
      <ol className="space-y-1">
        {batch.lines.map((line) => (
          <li key={line.position} className="text-sm" data-testid={`batch-line-${line.position}`}>
            <span className="text-ink" data-verbatim>
              {line.summary}
            </span>{" "}
            <span className="text-xs text-ink-muted">{lineSentence(t, line)}</span>
          </li>
        ))}
      </ol>
      {decide.error &&
        (asksToSignInAgain(decide.error) ? (
          <p role="status" className="text-xs text-ink-muted">
            {t("shell.automation.batch.signInAgain")}
          </p>
        ) : (
          <Refusal error={decide.error} />
        ))}
      {batch.state === "waiting" && (
        <div className="space-y-1">
          <p className="text-xs text-ink-muted">{t("shell.automation.batch.confirmHint")}</p>
          <div className="flex flex-wrap gap-2">
            <Button tone="primary" size="sm" disabled={decide.isPending} onClick={() => decide.mutate("confirm")}>
              {t("shell.automation.batch.confirm")}
            </Button>
            <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate("refuse")}>
              {t("shell.automation.batch.refuse")}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

type T = (key: MessageKey, values?: Record<string, string | number>) => string;

const RUN_TONES: Record<AutomationRun["state"], Tone> = { running: "waiting", succeeded: "ok", failed: "danger" };

/** A parameter's value as a reader takes it in: a table by its row count, a group by its field count, else as written. */
function valueOf(t: T, value: unknown): string {
  if (Array.isArray(value)) return t("shell.automation.runs.rows", { n: value.length });
  if (value !== null && typeof value === "object") return t("shell.automation.runs.fields", { n: Object.keys(value).length });
  return String(value);
}

/** A figure's value with its unit, or that the run did not write it. */
function figureValue(t: T, value: number | string | null | undefined, unit: string | null | undefined): string {
  if (value == null) return t("shell.automation.run.absent");
  return unit ? `${value} ${unit}` : `${value}`;
}

/** What a run says of itself, in sentences: how and when it started, what it ran and made, how long, its counts. */
function runSentences(t: T, run: AutomationRun): string[] {
  const said = [t("shell.automation.runs.when", { started: t(`shell.automation.runs.started.${run.started}`), when: fullDate(run.started_at) })];
  if (run.version != null) said.push(t("shell.automation.runs.revision", { n: run.version }));
  if (run.made_version != null) said.push(t("shell.automation.runs.made", { n: run.made_version }));
  if (run.duration_s != null) said.push(t("shell.automation.runs.duration", { seconds: Math.round(run.duration_s) }));
  said.push(t("shell.automation.runs.counts", { reads: run.reads, proposed: run.proposed, left: run.left_out }));
  if (run.batch_state)
    said.push(
      t("shell.automation.runs.batch", {
        state: run.batch_state === "recording" ? t("shell.automation.runs.recording") : t(`shell.automation.batch.state.${run.batch_state}`),
      }),
    );
  const params = Object.entries(run.params ?? {});
  if (params.length > 0) said.push(t("shell.automation.runs.params", { values: params.map(([name, value]) => `${name} = ${valueOf(t, value)}`).join(", ") }));
  return said;
}

/** The recipe's runs, newest first; one opens on the page with its calls, its failure and its batch. */
function Runs({ artifact, opened, locked }: { artifact: string; opened?: string; locked: boolean }) {
  const { t } = useMessages();
  const [open, setOpen] = useState<string | undefined>(opened);
  const read = useQuery({ queryKey: runsKey(artifact), queryFn: () => assistantsApi.artifactRuns(artifact), retry: false });
  const runs = read.data?.items ?? [];
  return (
    <div className="space-y-2" data-testid="automation-runs">
      <h3 className={LEGENDE}>{t("shell.automation.runs.title")}</h3>
      {read.data && runs.length === 0 && <p className="text-sm text-ink-muted">{t("shell.automation.runs.none")}</p>}
      <ol className="space-y-2">
        {runs.map((run) => (
          <li key={run.work_item_id} className="space-y-1 rounded border border-line p-2" data-testid={`run-${run.work_item_id}`}>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Badge tone={RUN_TONES[run.state]}>{t(`shell.automation.runs.state.${run.state}`)}</Badge>
              <span className="text-xs text-ink-muted">{run.key}</span>
              <Button size="sm" onClick={() => setOpen(open === run.work_item_id ? undefined : run.work_item_id)}>
                {open === run.work_item_id ? t("shell.automation.runs.close") : t("shell.automation.runs.open")}
              </Button>
            </div>
            <p className="text-xs text-ink-muted">{runSentences(t, run).join(" ")}</p>
            {run.failure && (
              <p role="alert" className="text-xs text-danger-text">
                {run.failure}
              </p>
            )}
            {open === run.work_item_id && <RunOf artifact={artifact} run={run} locked={locked} />}
          </li>
        ))}
      </ol>
    </div>
  );
}

/** One call line: how many calls of an operation, as whom, and what became of them; never what they carried. */
function callSentence(t: T, call: AutomationRunCall): string {
  return t("shell.automation.run.call", {
    count: call.count,
    operation: call.operation,
    connector: call.connector,
    identity: t(`shell.automation.run.identity.${call.identity ?? "none"}`),
    succeeded: call.succeeded,
    refused: call.refused,
    failed: call.failed,
    when: fullDate(call.last_at),
  });
}

/** An open run: its calls by operation, the last lines its script printed when it failed, its batch, and running it again. */
function RunOf({ artifact, run, locked }: { artifact: string; run: AutomationRun; locked: boolean }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const read = useQuery({ queryKey: ["artifact-run", artifact, run.work_item_id], queryFn: () => assistantsApi.artifactRun(artifact, run.work_item_id), retry: false });
  const again = useMutation({
    mutationFn: () => assistantsApi.makeArtifactAgain(artifact, { after: run.work_item_id, ...(run.version != null ? { version: run.version } : {}) }),
    onSuccess: () => void client.invalidateQueries({ queryKey: runsKey(artifact) }),
  });
  const replay = useMutation({
    mutationFn: () => assistantsApi.replayArtifact(artifact, { run: run.work_item_id }),
    onSuccess: () => void client.invalidateQueries({ queryKey: runsKey(artifact) }),
  });
  const detail = read.data;
  const replayed = run.started === "replay";
  return (
    <div className="space-y-2 border-t border-line pt-2" data-testid="automation-run-detail">
      {detail && (
        <>
          <h4 className={LEGENDE}>{t("shell.automation.run.calls")}</h4>
          {detail.calls.length === 0 ? (
            <p className="text-xs text-ink-muted">{t("shell.automation.run.noCalls")}</p>
          ) : (
            <ul className="space-y-1">
              {detail.calls.map((call) => (
                <li key={`${call.connector}__${call.operation}:${call.identity ?? "none"}`} className="text-xs text-ink">
                  {callSentence(t, call)}
                </li>
              ))}
            </ul>
          )}
          {replayed && (detail.comparison ?? []).length > 0 && (
            <>
              <h4 className={LEGENDE}>{t("shell.automation.run.comparison")}</h4>
              <table className="text-xs text-ink" data-testid="automation-run-comparison">
                <thead>
                  <tr className="text-left text-ink-muted">
                    <th className="pr-3 font-normal">{t("shell.automation.run.figureName")}</th>
                    <th className="pr-3 font-normal">{t("shell.automation.run.before")}</th>
                    <th className="pr-3 font-normal">{t("shell.automation.run.after")}</th>
                    <th className="font-normal">{t("shell.automation.run.difference")}</th>
                  </tr>
                </thead>
                <tbody>
                  {(detail.comparison ?? []).map((change) => (
                    <tr key={change.name} className={change.changed ? "font-medium" : undefined}>
                      <td className="pr-3">{change.name}</td>
                      <td className="pr-3">{figureValue(t, change.before, change.unit)}</td>
                      <td className="pr-3">{figureValue(t, change.after, change.unit)}</td>
                      <td>{change.difference == null ? (change.changed ? "" : t("shell.automation.run.unchanged")) : change.difference > 0 ? `+${change.difference}` : `${change.difference}`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          {(detail.figures ?? []).length > 0 && (
            <>
              <h4 className={LEGENDE}>{t("shell.automation.run.figures")}</h4>
              <ul className="space-y-1" data-testid="automation-run-figures">
                {(detail.figures ?? []).map((figure) => (
                  <li key={figure.name} className="text-xs text-ink">
                    {t("shell.automation.run.figure", { name: figure.name, value: `${figure.value}${figure.unit ? ` ${figure.unit}` : ""}` })}
                  </li>
                ))}
              </ul>
            </>
          )}
          {detail.figures_refused && <p className="text-xs text-ink-muted">{t("shell.automation.run.figuresRefused", { why: detail.figures_refused })}</p>}
          {detail.state !== "failed" && (detail.printed ?? []).length > 0 && (
            <>
              <h4 className={LEGENDE}>{t("shell.automation.run.printed")}</h4>
              <pre className="max-h-64 overflow-auto rounded bg-surface-sunken p-2 text-xs text-ink" data-verbatim data-testid="automation-run-printed">
                {(detail.printed ?? []).join("\n")}
              </pre>
            </>
          )}
          {(detail.output ?? []).length > 0 && (
            <>
              <h4 className={LEGENDE}>{t("shell.automation.run.output")}</h4>
              <pre className="max-h-64 overflow-auto rounded bg-surface-sunken p-2 text-xs text-ink" data-verbatim data-testid="automation-run-output">
                {(detail.output ?? []).join("\n")}
              </pre>
            </>
          )}
        </>
      )}
      {run.batch_id && run.batch_state !== "recording" && <LastBatch id={run.batch_id} />}
      {replayed && <p className="text-xs text-ink-muted">{t("shell.automation.run.replayNote")}</p>}
      {!locked && !replayed && (
      <div className="space-y-1">
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={again.isPending} onClick={() => again.mutate()}>
            {t("shell.automation.run.again")}
          </Button>
          {run.state !== "running" && (
            <Button size="sm" tone="default" disabled={replay.isPending} onClick={() => replay.mutate()}>
              {t("shell.automation.run.replay")}
            </Button>
          )}
        </div>
        {again.data && <p className="text-xs text-ink-muted">{t("shell.automation.run.startedAgain", { key: again.data.key })}</p>}
        {replay.data && <p className="text-xs text-ink-muted">{t("shell.automation.run.replayStarted", { key: replay.data.key })}</p>}
        {[again.error, replay.error].map(
          (error, index) =>
            error && (
              <Refusal key={index} error={error} />
            ),
        )}
      </div>
      )}
    </div>
  );
}

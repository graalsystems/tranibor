// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ArtifactRecipe, ArtifactRecipeReach, ArtifactRecipeRevision, ArtifactSchedule, WriteBatch, WriteBatchLine } from "@tranibor/contracts/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Button, Input, LEGENDE, Select, type Tone } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";
import { fullDate, shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";

/** The schedule a person starts from: every Monday at seven. */
export const DEFAULT_CRON = "0 7 * * 1";

const recipeKey = (artifact: string) => ["artifact-recipe", artifact];
const scheduleKey = (artifact: string) => ["artifact-schedule", artifact];

/** The revision a version belongs to: the versions in a row one script made. */
export function revisionOf(recipe: ArtifactRecipe, version: number | null | undefined): ArtifactRecipeRevision | undefined {
  if (version == null) return undefined;
  return recipe.revisions.find((r) => r.version <= version && version <= r.last_version);
}

/** What a refusal says, in the server's sentence when it gave one. */
function said(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : String(error);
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
 * artifact without a recipe draws nothing. Its parameters are the form beside it (`RecipeParams`).
 */
export function Automation({ artifact }: { artifact: string }) {
  const read = useQuery({ queryKey: recipeKey(artifact), queryFn: () => assistantsApi.artifactRecipe(artifact), retry: false });
  // Nothing to draw without a recipe: a refusal (404, 409 `no_recipe`) or an answer that is not one.
  if (!Array.isArray(read.data?.revisions) || read.data.revisions.length === 0) return null;
  return <AutomationOf artifact={artifact} recipe={read.data} />;
}

function AutomationOf({ artifact, recipe }: { artifact: string; recipe: ArtifactRecipe }) {
  const { t } = useMessages();
  const current = revisionOf(recipe, recipe.current_version) ?? recipe.revisions[0];
  const isAutomation = recipe.revisions.some((r) => r.tools.length > 0);
  const title = isAutomation ? t("shell.automation.title") : t("shell.automation.recipeTitle");
  return (
    <section aria-label={title} data-testid="automation" className="space-y-5 rounded-md border border-line bg-surface p-4">
      <div className="space-y-1">
        <h2 className="text-sm font-semibold text-ink">{title}</h2>
        <p className="text-xs text-ink-muted">{t(isAutomation ? "shell.automation.lead" : "shell.automation.recipeLead")}</p>
      </div>
      <RunNow artifact={artifact} />
      <ScheduleOf artifact={artifact} recipe={recipe} />
      {current && current.tools.length > 0 && <Reaches artifact={artifact} recipe={recipe} />}
      <Revisions artifact={artifact} recipe={recipe} />
      {recipe.last_batch_id && <LastBatch id={recipe.last_batch_id} />}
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
        <p role="alert" className="text-xs text-danger-text">
          {said(run.error)}
        </p>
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
  return <ScheduleForm key={read.data?.updated_at ?? "none"} artifact={artifact} recipe={recipe} schedule={read.data ?? null} onDone={() => client.invalidateQueries({ queryKey: recipeKey(artifact) })} />;
}

function ScheduleForm({ artifact, recipe, schedule, onDone }: { artifact: string; recipe: ArtifactRecipe; schedule: ArtifactSchedule | null; onDone: () => void }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const scheduled = revisionOf(recipe, schedule?.version ?? recipe.scheduled_version);
  const [cron, setCron] = useState(schedule?.cron ?? DEFAULT_CRON);
  const [timezone, setTimezone] = useState(schedule?.timezone ?? "UTC");
  const [version, setVersion] = useState<number>((scheduled ?? recipe.revisions[0])?.last_version ?? recipe.current_version);
  const save = useMutation({
    mutationFn: () => assistantsApi.setArtifactSchedule(artifact, { cron, timezone, enabled: true, version }),
    onSuccess: (answer) => {
      client.setQueryData(scheduleKey(artifact), answer);
      onDone();
    },
  });
  const remove = useMutation({
    mutationFn: () => assistantsApi.deleteArtifactSchedule(artifact),
    onSuccess: () => {
      client.setQueryData(scheduleKey(artifact), null);
      onDone();
    },
  });
  const failed = save.error ?? remove.error;
  return (
    <div className="space-y-2" data-testid="automation-schedule">
      <h3 className={LEGENDE}>{t("shell.automation.schedule.title")}</h3>
      {schedule ? (
        <p className="text-sm text-ink" data-testid="automation-schedule-state">
          {schedule.enabled && schedule.next_run_at
            ? t("shell.automation.schedule.next", { when: fullDate(schedule.next_run_at), cron: schedule.cron, timezone: schedule.timezone })
            : t("shell.automation.schedule.off", { cron: schedule.cron, timezone: schedule.timezone })}{" "}
          {scheduled && t("shell.automation.schedule.runs", { revision: revisionLabel(t, scheduled) })}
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
      <div className="grid gap-2 sm:grid-cols-3">
        <label className="space-y-1 text-xs text-ink-muted">
          <span>{t("shell.automation.schedule.cron")}</span>
          <Input value={cron} onChange={(event) => setCron(event.target.value)} />
        </label>
        <label className="space-y-1 text-xs text-ink-muted">
          <span>{t("shell.automation.schedule.timezone")}</span>
          <Input value={timezone} onChange={(event) => setTimezone(event.target.value)} />
        </label>
        <label className="space-y-1 text-xs text-ink-muted">
          <span>{t("shell.automation.schedule.revision")}</span>
          <Select value={String(version)} onChange={(event) => setVersion(Number(event.target.value))}>
            {recipe.revisions.map((revision) => (
              <option key={revision.version} value={revision.last_version}>
                {revisionLabel(t, revision)}
              </option>
            ))}
          </Select>
        </label>
      </div>
      <p className="text-xs text-ink-muted">{t("shell.automation.schedule.hint")}</p>
      {failed && (
        <p role="alert" className="text-xs text-danger-text">
          {said(failed)}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" disabled={save.isPending} onClick={() => save.mutate()}>
          {schedule ? t("shell.automation.schedule.save") : t("shell.automation.schedule.set")}
        </Button>
        {schedule && (
          <Button size="sm" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {t("shell.automation.schedule.remove")}
          </Button>
        )}
      </div>
    </div>
  );
}

const REACH_TONES: Record<ArtifactRecipeReach["on_schedule"], Tone> = { reaches: "ok", proposes: "accent", needs_you: "warn", not_offered: "danger" };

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

function Revisions({ artifact, recipe }: { artifact: string; recipe: ArtifactRecipe }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const current = revisionOf(recipe, recipe.current_version);
  const scheduled = revisionOf(recipe, recipe.scheduled_version);
  const schedule = useSchedule(artifact).data ?? null;
  const run = useMutation({ mutationFn: (version: number) => assistantsApi.makeArtifactAgain(artifact, { version }) });
  const move = useMutation({
    mutationFn: (version: number) =>
      assistantsApi.setArtifactSchedule(artifact, { cron: schedule?.cron ?? DEFAULT_CRON, timezone: schedule?.timezone ?? "UTC", enabled: true, version }),
    onSuccess: (answer) => {
      client.setQueryData(scheduleKey(artifact), answer);
      void client.invalidateQueries({ queryKey: recipeKey(artifact) });
    },
  });
  const failed = run.error ?? move.error;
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
            <div className="flex flex-wrap gap-2">
              {revision !== current && (
                <Button size="sm" disabled={run.isPending} onClick={() => run.mutate(revision.last_version)}>
                  {t("shell.automation.revisions.runThis")}
                </Button>
              )}
              {schedule && revision !== scheduled && (
                <Button size="sm" disabled={move.isPending} onClick={() => move.mutate(revision.last_version)}>
                  {t("shell.automation.revisions.moveHere")}
                </Button>
              )}
            </div>
          </li>
        ))}
      </ol>
      {run.data && <p className="text-xs text-ink-muted">{t("shell.automation.startedEarlier", { key: run.data.key })}</p>}
      {failed && (
        <p role="alert" className="text-xs text-danger-text">
          {said(failed)}
        </p>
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
          <p role="alert" className="text-xs text-danger-text">
            {said(decide.error)}
          </p>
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

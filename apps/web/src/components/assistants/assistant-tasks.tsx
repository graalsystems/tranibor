// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  SchedulePicker,
  ScheduleText,
  type ScheduleValue,
} from "@/components/schedule/schedule-picker";
import { Badge, Button, Card, Empty, ErrorNote, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import {
  assistantsApi,
  delegationConsentOutcome,
  offlineConsentUrl,
  withoutDelegationConsentOutcome,
  type Delegation,
  type TaskSubscription,
} from "@/lib/assistants-api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { browserTimezone, DEFAULT_CRON, nextRun } from "@/lib/schedule";
import { rich } from "./rich";

type Ref = { org: string; slug: string };
type Decl = { name: string; delegation: string; schedulable: boolean };

async function subscription(
  ref: Ref,
  task: string,
): Promise<TaskSubscription | null> {
  try {
    return await assistantsApi.task(ref.org, ref.slug, task);
  } catch (cause) {
    if (cause instanceof ApiError && cause.status === 404) return null;
    throw cause;
  }
}

type NeedShown = { need: string; operations: string[] };

/**
 * The signed-in person's name, from the session's `/me` (the console already holds it): the reads of a task are
 * made in their name. Their address when the name is empty; `null` while it is not known.
 */
function useOwnName(): string | null {
  const me = useQuery({
    queryKey: ["me"],
    queryFn: () => api.me(),
    retry: false,
  });
  return me.data?.display_name || me.data?.email || null;
}

/** Whether a delegation no longer holds by its date, whatever status the list last gave it. */
function expired(delegation: Delegation): boolean {
  return (
    delegation.status === "expired" ||
    (delegation.status === "active" &&
      Date.parse(delegation.expires_at) <= Date.now())
  );
}

/**
 * As whom a task reads and the state of its delegation (ADR 0338 §4), from the delegations the console already
 * lists: in the person's name under an active delegation until a date, or none, suspended or expired, with what to
 * do; the needs a delegation reads with the organisation's own account are said apart.
 */
function ReadsAs({ current }: { current: Delegation | undefined }) {
  const { t } = useMessages();
  const own = useOwnName();
  const who = own ?? t("assistants.tasks.yourAccount");
  const until = current
    ? new Date(current.expires_at).toLocaleDateString()
    : "";
  const sentence = !current
    ? t("assistants.tasks.identity.missing", { who })
    : expired(current)
      ? t("assistants.tasks.identity.expired", { who, until })
      : current.status === "active"
        ? t("assistants.tasks.identity.active", { who, until })
        : t("assistants.tasks.identity.suspended", { who });
  const service = (current?.needs ?? []).filter(
    (n) => n.identity === "service",
  );
  return (
    <p className="text-sm text-ink" data-testid="task-identity">
      {sentence}
      {service.length > 0 &&
        ` ${t("assistants.tasks.identity.service", {
          needs: service.map((n) => n.need).join(", "),
        })}`}
    </p>
  );
}

/** The needs a delegation covers, as one line. */
function needsOf(delegation: Delegation): string {
  return delegation.needs
    .map((n) => `${n.need} (${n.operations.join(", ")})`)
    .join("; ");
}

/**
 * The standing delegation of a task that reads on the person's behalf: what it covers, until when, and the
 * two gestures: agree to the exact list of needs the API shows, and revoke at once. When the identity provider
 * will not issue the offline token by exchange, agreeing goes to the provider and back (ADR 0137): the page then
 * says whether the provider agreed.
 */
function DelegationControls({
  org,
  slug,
  task,
  subscribed,
}: Ref & { task: string; subscribed: boolean }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const key = ["assistant-delegations"];
  const all = useQuery({
    queryKey: key,
    queryFn: () => assistantsApi.delegations(),
  });
  const current = (all.data?.items ?? []).find(
    (d) =>
      d.org === org &&
      d.assistant === slug &&
      d.task === task &&
      d.status !== "revoked",
  );
  const [needs, setNeeds] = useState<NeedShown[] | null>(null);
  // Back from the identity provider (ADR 0137): what it answered, said once.
  const [arrived] = useState(() =>
    typeof window === "undefined"
      ? null
      : delegationConsentOutcome(window.location.search, task),
  );
  const [error, setError] = useState<string | null>(
    arrived && !arrived.agreed
      ? arrived.reason || t("assistants.common.refused")
      : null,
  );
  useEffect(() => {
    // Dropped from the address, so that a reload does not say it again.
    if (!arrived) return;
    window.history.replaceState(
      window.history.state,
      "",
      withoutDelegationConsentOutcome(window.location.href),
    );
  }, [arrived]);

  async function agree(agreeTo: string[]) {
    setError(null);
    try {
      await assistantsApi.agreeDelegation({
        org,
        assistant: slug,
        task,
        agree_to: agreeTo,
      });
      setNeeds(null);
      await client.invalidateQueries({ queryKey: key });
    } catch (cause) {
      // The provider issues the offline token only to a person who agrees at the provider: go there.
      const consent = offlineConsentUrl(cause);
      if (consent) {
        window.location.assign(consent);
        return;
      }
      // The 409 of a first agreement carries the exact needs: they are shown, then agreed to.
      const extra =
        cause instanceof ApiError
          ? (cause.problem as unknown as { needs?: NeedShown[] })
          : null;
      if (extra?.needs && agreeTo.length === 0) {
        setNeeds(extra.needs);
        return;
      }
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
    }
  }
  async function revoke(id: string) {
    setError(null);
    try {
      await assistantsApi.revokeDelegation(id);
      await client.invalidateQueries({ queryKey: key });
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
    }
  }

  return (
    <div
      className="space-y-2 rounded border border-line p-2 text-sm"
      aria-label={t("assistants.tasks.delegation")}
    >
      {all.isSuccess && <ReadsAs current={current} />}
      {current ? (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <Badge
              tone={
                current.status === "active" && !expired(current)
                  ? "succeeded"
                  : "waiting"
              }
            >
              {expired(current) ? "expired" : current.status}
            </Badge>
            <span className="text-ink-muted">
              {t("assistants.tasks.reads", {
                needs: needsOf(current),
                until: new Date(current.expires_at).toLocaleDateString(),
              })}
            </span>
          </div>
          {current.suspended_reason && (
            <ErrorNote>{current.suspended_reason}</ErrorNote>
          )}
          <div className="flex flex-wrap gap-2">
            {(current.status !== "active" || expired(current)) && (
              <Button
                size="sm"
                tone="default"
                onClick={() => void agree(current.needs.map((n) => n.need))}
              >
                {t("assistants.tasks.agreeAgain")}
              </Button>
            )}
            <Button
              size="sm"
              tone="danger"
              onClick={() => void revoke(current.id)}
            >
              {t("assistants.tasks.revokeDelegation")}
            </Button>
          </div>
        </>
      ) : needs ? (
        <>
          <p>
            {rich(t("assistants.tasks.agreeing"), {
              needs: (
                <strong>
                  {needs
                    .map((n) => `${n.need} (${n.operations.join(", ")})`)
                    .join("; ")}
                </strong>
              ),
            })}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              tone="primary"
              onClick={() => void agree(needs.map((n) => n.need))}
            >
              {t("assistants.tasks.agree")}
            </Button>
            <Button size="sm" tone="default" onClick={() => setNeeds(null)}>
              {t("assistants.common.cancel")}
            </Button>
          </div>
        </>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            tone="default"
            disabled={!subscribed}
            onClick={() => void agree([])}
          >
            {t("assistants.tasks.review")}
          </Button>
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

function TaskCard({ org, slug, task }: Ref & { task: Decl }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const key = ["assistant-task", org, slug, task.name];
  const current = useQuery({
    queryKey: key,
    queryFn: () => subscription({ org, slug }, task.name),
  });
  const sub = current.data;
  const [kind, setKind] = useState<"on_demand" | "schedule" | "poll">(
    "on_demand",
  );
  const [when, setWhen] = useState<ScheduleValue>({
    cron: DEFAULT_CRON,
    timezone: browserTimezone(),
  });
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(work: () => Promise<string | void>) {
    setError(null);
    setMessage(null);
    try {
      const said = await work();
      if (said) setMessage(said);
      await client.invalidateQueries({ queryKey: key });
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
    }
  }

  const effectiveKind = sub?.trigger.kind ?? kind;
  return (
    <Card title={task.name.replaceAll("_", " ")} padding="sm">
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {sub ? (
            <>
              <Badge tone={sub.enabled ? "succeeded" : "neutral"}>
                {sub.enabled
                  ? t("assistants.tasks.subscribed")
                  : t("assistants.tasks.paused")}
              </Badge>
              <span className="text-ink-muted">
                {sub.trigger.kind === "on_demand" ? (
                  t("assistants.tasks.onDemand")
                ) : sub.trigger.cron ? (
                  // The API gives no next run for a subscription: the console estimates it from the cron and zone.
                  <ScheduleText
                    cron={sub.trigger.cron}
                    timezone={sub.trigger.timezone ?? "UTC"}
                    next={
                      sub.enabled
                        ? nextRun(
                            sub.trigger.cron,
                            sub.trigger.timezone ?? "UTC",
                          )
                        : null
                    }
                  />
                ) : (
                  sub.trigger.kind
                )}
              </span>
              {sub.last_run_at && (
                <span className="text-xs text-ink-muted">
                  {t("assistants.tasks.lastRun", {
                    when: relative(sub.last_run_at),
                  })}
                </span>
              )}
            </>
          ) : (
            <Badge tone="neutral">{t("assistants.tasks.notSubscribed")}</Badge>
          )}
        </div>
        {task.delegation !== "read_only" && (
          <p className="text-xs text-ink-muted" data-testid="task-identity">
            {t("assistants.tasks.identity.serviceOnly")}
          </p>
        )}
        {task.delegation === "read_only" && (
          <DelegationControls
            org={org}
            slug={slug}
            task={task.name}
            subscribed={!!sub}
          />
        )}
        {sub?.last_refusal && (
          <ErrorNote>
            {t("assistants.tasks.lastRefused", { reason: sub.last_refusal })}
          </ErrorNote>
        )}
        {!sub && (
          <div className="flex flex-wrap items-end gap-2">
            <label className="space-y-1 text-xs text-ink-muted">
              {t("assistants.tasks.runs")}
              <Select
                value={kind}
                onChange={(e) => setKind(e.target.value as typeof kind)}
              >
                <option value="on_demand">
                  {t("assistants.tasks.onDemand")}
                </option>
                {task.schedulable && (
                  <option value="schedule">
                    {t("assistants.tasks.onSchedule")}
                  </option>
                )}
              </Select>
            </label>
            {effectiveKind === "schedule" && (
              <div className="w-full">
                <SchedulePicker value={when} onChange={setWhen} />
              </div>
            )}
          </div>
        )}
        {message && <p className="text-sm text-ink-muted">{message}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex flex-wrap gap-2">
          {!sub ? (
            <Button
              tone="primary"
              size="sm"
              onClick={() =>
                void run(async () => {
                  await assistantsApi.putTask(org, slug, task.name, {
                    kind,
                    cron: kind === "schedule" ? when.cron : null,
                    timezone: kind === "schedule" ? when.timezone : null,
                    enabled: true,
                  });
                })
              }
            >
              {t("assistants.tasks.subscribe")}
            </Button>
          ) : (
            <>
              <Button
                size="sm"
                tone="default"
                onClick={() =>
                  void run(
                    async () =>
                      void (await assistantsApi.putTask(org, slug, task.name, {
                        enabled: !sub.enabled,
                      })),
                  )
                }
              >
                {sub.enabled
                  ? t("assistants.tasks.pause")
                  : t("assistants.common.resume")}
              </Button>
              <Button
                size="sm"
                tone="danger"
                onClick={() =>
                  void run(() => assistantsApi.deleteTask(org, slug, task.name))
                }
              >
                {t("assistants.tasks.unsubscribe")}
              </Button>
            </>
          )}
          <Button
            size="sm"
            tone="default"
            onClick={() =>
              void run(async () => {
                const started = await assistantsApi.runTask(
                  org,
                  slug,
                  task.name,
                );
                return t("assistants.tasks.started", { key: started.key });
              })
            }
          >
            {t("assistants.tasks.runNow")}
          </Button>
        </div>
      </div>
    </Card>
  );
}

/** The tasks an assistant offers: subscribe on a schedule chosen as a sentence, run now, unsubscribe. */
export function AssistantTasks({ org, slug, tasks }: Ref & { tasks: Decl[] }) {
  const { t } = useMessages();
  if (tasks.length === 0)
    return (
      <Empty title={t("assistants.tasks.noTaskTitle")}>
        {t("assistants.tasks.noTask")}
      </Empty>
    );
  return (
    <div className="space-y-3">
      {tasks.map((task) => (
        <TaskCard key={task.name} org={org} slug={slug} task={task} />
      ))}
    </div>
  );
}

// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { usePlatformRelease } from "@/components/outposts/install-outpost";
import { Badge, Card, Empty, Lead, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  claudeConnected,
  connectClaudeStep,
  type ConnectClaudeStep,
} from "@/lib/my-runners";
import { presence } from "@/lib/outposts";
import type { PersonalRunner, PersonalRunnerInstance } from "@/lib/types";

/**
 * My runner (S89-54, ADR 0262): the person's own machines, what each announced (modes, provider names, never a
 * value), when it was last seen, the runs that wait for it, and for each whether Claude is connected with the one
 * next step that connects it. There is no field for a token here or anywhere (ADR 0264 §4): the step is a link or
 * a command the person runs on their own machine.
 */
export function MyRunners() {
  const { t } = useMessages();
  const runners = useQuery({ queryKey: ["my-runners"], queryFn: () => api.myRunners() });
  const methods = useQuery({
    queryKey: ["auth-methods"],
    queryFn: () => api.authMethods(),
    staleTime: Infinity,
    retry: false,
  });
  const release = usePlatformRelease();
  const items = runners.data?.items ?? [];
  return (
    <div className="space-y-4">
      <Lead>{t("shell.myRunners.lead")}</Lead>
      <ReadState lecture={runners} quoi={t("shell.myRunners.reading")} />
      {runners.data && items.length === 0 && <Empty>{t("shell.myRunners.empty")}</Empty>}
      {items.map((runner) => (
        <RunnerCard key={runner.slug} runner={runner} posture={methods.data?.posture} release={release} />
      ))}
    </div>
  );
}

function RunnerCard({
  runner,
  posture,
  release,
}: {
  runner: PersonalRunner;
  posture: "organisation" | "personal" | undefined;
  release: string | null;
}) {
  const { t } = useMessages();
  const seen = presence(runner);
  return (
    <Card
      title={t("shell.myRunners.org", { org: runner.org })}
      verbatimTitle
      action={<Badge tone={seen.online ? "ok" : "neutral"}>{seen.label}</Badge>}
      data-testid={`my-runner-${runner.org}`}
    >
      <p className="text-sm text-ink-muted" data-testid="runs-waiting">
        {runner.runs_waiting === 1
          ? t("shell.myRunners.waitingOne")
          : t("shell.myRunners.waiting", { count: runner.runs_waiting })}
      </p>
      {runner.paused_by && (
        <p className="text-sm text-ink-muted">{t("shell.myRunners.pausedBy", { who: runner.paused_by })}</p>
      )}
      {runner.instances.length === 0 ? (
        <p className="mt-2 text-sm">{t("shell.myRunners.noInstances")}</p>
      ) : (
        <ul className="mt-3 space-y-3" aria-label={t("shell.myRunners.instances")}>
          {runner.instances.map((instance) => (
            <InstanceRow key={instance.id} instance={instance} posture={posture} release={release} />
          ))}
        </ul>
      )}
    </Card>
  );
}

function InstanceRow({
  instance,
  posture,
  release,
}: {
  instance: PersonalRunnerInstance;
  posture: "organisation" | "personal" | undefined;
  release: string | null;
}) {
  const { t } = useMessages();
  const seen = presence(instance);
  const connected = claudeConnected(instance);
  return (
    <li className="rounded-md border border-line p-3 text-sm" data-testid={`instance-${instance.id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-mono text-xs" data-verbatim>
          {instance.facts.hostname ?? instance.id}
        </span>
        <Badge tone={connected ? "ok" : "warn"} data-testid="claude-state">
          {connected ? t("shell.myRunners.claudeConnected") : t("shell.myRunners.claudeNot")}
        </Badge>
      </div>
      <dl className="mt-2 grid gap-x-4 gap-y-1 sm:grid-cols-[auto_1fr]">
        <dt className="text-ink-muted">{t("shell.myRunners.modes")}</dt>
        <dd data-verbatim>{instance.modes.join(", ") || t("shell.myRunners.modesNone")}</dd>
        <dt className="text-ink-muted">{t("shell.myRunners.providers")}</dt>
        <dd data-verbatim>{instance.providers.join(", ") || t("shell.myRunners.providersNone")}</dd>
        <dt className="text-ink-muted">{t("shell.myRunners.lastSeen")}</dt>
        <dd>{seen.label}</dd>
        <dd className="sm:col-span-2 text-ink-muted">
          {t("shell.myRunners.running", { running: instance.runs_running, capacity: instance.capacity })}
        </dd>
      </dl>
      {!connected && (
        <div className="mt-2" data-testid="next-step">
          <p className="font-medium">{t("shell.myRunners.next")}</p>
          <Step step={connectClaudeStep(posture, instance, release)} />
        </div>
      )}
    </li>
  );
}

/** The step: a link that only opens the desktop app's window, or a command to copy; never a field. */
function Step({ step }: { step: ConnectClaudeStep }) {
  const { t } = useMessages();
  if (step.kind === "link") {
    return (
      <p>
        <a href={step.href} className="underline" data-verbatim>
          {t("shell.myRunners.stepLink")}
        </a>
        <span className="block text-xs text-ink-muted">{t("shell.myRunners.stepLinkNote")}</span>
      </p>
    );
  }
  return (
    <div>
      <p>{step.kind === "cli" ? t("shell.myRunners.stepCli") : t("shell.myRunners.stepDocker")}</p>
      <pre className="mt-1 overflow-x-auto rounded bg-surface-sunken px-2 py-1 font-mono text-xs" data-verbatim>
        {step.command}
      </pre>
    </div>
  );
}

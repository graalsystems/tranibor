// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { usePlatformRelease } from "@/components/outposts/install-outpost";
import { DataTable, type DataColumn } from "@/components/data-table";
import { Badge, Card, Empty, Lead, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { claudeConnected, connectClaudeStep, type ConnectClaudeStep } from "@/lib/my-runners";
import { myRunnersQuery, personalRunnersNotServed } from "@/lib/my-runners-query";
import { presence } from "@/lib/outposts";
import type { PersonalRunner, PersonalRunnerInstance } from "@/lib/types";

/** One machine of mine, with the organisation its runner belongs to. */
interface MyInstance {
  runner: PersonalRunner;
  instance: PersonalRunnerInstance;
}

/**
 * My runner (S89-54, ADR 0262; OR-1204A-me-runners, ADR 0265): the person's own machines in one table — the
 * machine, its organisation, whether Claude is connected, what it announced (modes, provider names, never a
 * value), when it was last seen, what it runs — searchable, sortable, in pages; above it, per organisation, the
 * runs that wait for it; below it, for each machine where Claude is not connected, the one next step that
 * connects it. There is no field for a token here or anywhere (ADR 0264 §4): the step is a link or a command the
 * person runs on their own machine. No Create (a machine is enrolled from itself), no gesture (the API offers
 * none on one's own runner) and no machine page: a row opens nothing. Where the deployment does not serve
 * personal runners (the route answers 404, S89-90) the page says so in one sentence.
 */
export function MyRunners() {
  const { t } = useMessages();
  const runners = useQuery(myRunnersQuery);
  // The route answers 404 where personal runners are off: that is said plainly, not shown as a failed read.
  const notServed = personalRunnersNotServed(runners.error);
  const methods = useQuery({
    queryKey: ["auth-methods"],
    queryFn: () => api.authMethods(),
    staleTime: Infinity,
    retry: false,
  });
  const release = usePlatformRelease();
  const items = runners.data?.items ?? [];
  const machines: MyInstance[] = items.flatMap((runner) =>
    runner.instances.map((instance) => ({ runner, instance })),
  );
  const unconnected = machines.filter(({ instance }) => !claudeConnected(instance));
  const columns: DataColumn<MyInstance>[] = [
    {
      key: "machine",
      header: t("shell.myRunners.col.machine"),
      cell: ({ instance }) => (
        <span className="font-mono text-xs" data-verbatim>
          {instance.facts.hostname ?? instance.id}
        </span>
      ),
      sortValue: ({ instance }) => instance.facts.hostname ?? instance.id,
    },
    {
      key: "org",
      header: t("shell.myRunners.col.org"),
      cell: ({ runner }) => <span data-verbatim>{runner.org}</span>,
      sortValue: ({ runner }) => runner.org,
    },
    {
      key: "claude",
      header: t("shell.myRunners.col.claude"),
      cell: ({ instance }) => {
        const connected = claudeConnected(instance);
        return (
          <Badge tone={connected ? "ok" : "warn"} data-testid="claude-state">
            {connected ? t("shell.myRunners.claudeConnected") : t("shell.myRunners.claudeNot")}
          </Badge>
        );
      },
      sortValue: ({ instance }) => (claudeConnected(instance) ? 1 : 0),
    },
    {
      key: "modes",
      header: t("shell.myRunners.modes"),
      cell: ({ instance }) => (
        <span data-verbatim>{instance.modes.join(", ") || t("shell.myRunners.modesNone")}</span>
      ),
      sortValue: ({ instance }) => instance.modes.join(", "),
    },
    {
      key: "providers",
      header: t("shell.myRunners.providers"),
      cell: ({ instance }) => (
        <span data-verbatim>{instance.providers.join(", ") || t("shell.myRunners.providersNone")}</span>
      ),
      sortValue: ({ instance }) => instance.providers.join(", "),
    },
    {
      key: "lastSeen",
      header: t("shell.myRunners.lastSeen"),
      cell: ({ instance }) => presence(instance).label,
      sortValue: ({ instance }) => instance.last_seen_at,
    },
    {
      key: "running",
      header: t("shell.myRunners.col.running"),
      cell: ({ instance }) => (
        <span className="text-ink-muted">
          {t("shell.myRunners.running", { running: instance.runs_running, capacity: instance.capacity })}
        </span>
      ),
      sortValue: ({ instance }) => instance.runs_running,
    },
  ];
  return (
    <div className="space-y-4">
      <Lead>{t("shell.myRunners.lead")}</Lead>
      {notServed ? (
        <Empty>{t("shell.myRunners.notServed")}</Empty>
      ) : (
        <ReadState lecture={runners} quoi={t("shell.myRunners.reading")} />
      )}
      {runners.data && items.length === 0 && <Empty>{t("shell.myRunners.empty")}</Empty>}
      {items.map((runner) => (
        <RunnerSummary key={runner.slug} runner={runner} />
      ))}
      {machines.length > 0 && (
        <DataTable
          rows={machines}
          columns={columns}
          rowKey={({ instance }) => instance.id}
          rowTestId={({ instance }) => `instance-${instance.id}`}
          searchText={({ runner, instance }) =>
            [runner.org, instance.facts.hostname, instance.id, ...instance.modes, ...instance.providers]
              .filter(Boolean)
              .join(" ")
          }
          searchPlaceholder={t("shell.myRunners.search")}
          caption={t("shell.myRunners.instances")}
          initialSort={{ key: "machine", direction: "asc" }}
        />
      )}
      {unconnected.map(({ instance }) => (
        <Card
          key={instance.id}
          title={t("shell.myRunners.nextOn", { machine: instance.facts.hostname ?? instance.id })}
          verbatimTitle
          data-testid={`step-${instance.id}`}
        >
          <div data-testid="next-step">
            <p className="font-medium">{t("shell.myRunners.next")}</p>
            <Step step={connectClaudeStep(methods.data?.posture, instance, release)} />
          </div>
        </Card>
      ))}
    </div>
  );
}

/** What one organisation's runner says as a whole: whether anyone is there, the runs that wait, a pause. */
function RunnerSummary({ runner }: { runner: PersonalRunner }) {
  const { t } = useMessages();
  const seen = presence(runner);
  return (
    <div
      className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm"
      data-testid={`my-runner-${runner.org}`}
    >
      <span className="font-medium" data-verbatim>
        {t("shell.myRunners.org", { org: runner.org })}
      </span>
      <Badge tone={seen.online ? "ok" : "neutral"}>{seen.label}</Badge>
      <span className="text-ink-muted" data-testid="runs-waiting">
        {runner.runs_waiting === 1
          ? t("shell.myRunners.waitingOne")
          : t("shell.myRunners.waiting", { count: runner.runs_waiting })}
      </span>
      {runner.paused_by && (
        <span className="text-ink-muted">{t("shell.myRunners.pausedBy", { who: runner.paused_by })}</span>
      )}
      {runner.instances.length === 0 && <span>{t("shell.myRunners.noInstances")}</span>}
    </div>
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

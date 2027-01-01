// SPDX-License-Identifier: Apache-2.0
"use client";

import { DiscussionsAbout } from "@/components/ask/discussions-about";
import { ImportedBadge } from "@/components/imported-badge";
import { QueuedReason } from "@/components/queued-reason";
import { RunPhases } from "@/components/run-phases";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { DecisionBar } from "@/components/decision-bar";
import { JourneyMap } from "@/components/journey/journey-map";
import { parked } from "@/components/journey/model";
import {
  ActorIcon,
  Breadcrumbs,
  Button,
  buttonClasses,
  Card,
  CostChip,
  Dot,
  Empty,
  ErrorNote,
  Heading,
  StateBadge,
  tonDActeur,
} from "@/components/ui";
import { api } from "@/lib/api";
import { factsOf, groupArtifacts } from "@/lib/artifacts";
import { relative, shortDate, tokens, usd } from "@/lib/format";
import { RISK_LEVELS, SIZE_LEVELS } from "@/lib/levels";
import type { DecisionDraft, WorkItemJourney } from "@/lib/types";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { ReplayStage } from "@/components/replay-stage";
import { StopWithReason } from "@/components/activity/stop";
import { AgentProposal } from "@/components/agent-proposal";
import { ChangeBrief } from "@/components/change-brief";
import { requestBriefOf } from "@/lib/change-brief";
import { ArtifactFacts } from "@/components/artifact-value";
import { Artifacts } from "@/components/artifacts";
import { FilesCard } from "@/components/ticket/files-card";
import { attachmentRule, handedFiles } from "@/lib/attachments";
import { LevelBadge } from "@/components/level-badge";
import { Passages } from "@/components/passages";
import { Provenance } from "@/components/provenance";
import { TrackerCard } from "@/components/who-writes";
import { viaInWords } from "@/lib/who-writes";
import { ChangeWorkflow } from "@/components/ticket/change-workflow";
import { ItemComment } from "@/components/ticket/item-comment";
import { ReceivedMessages } from "@/components/ticket/received-messages";
import { NextStepBanner } from "@/components/ticket/next-step-banner";
import { PendingMigrationNote } from "@/components/ticket/pending-migration";
import { HeldByNote } from "@/components/ticket/held-by";
import { WorkLocally } from "@/components/code/work-locally";
import { ChangeSet, ScopeFacts } from "@/components/ticket/change-set";
import { LongText, RequestCard } from "@/components/ticket/request-card";
import { RequestAssignee } from "@/components/ticket/request-assignee";
import { ResponsibleRow } from "@/components/ticket/responsible";
import { DecisionDraftCard } from "@/components/ticket/decision-draft";
import { runOutcome } from "@/components/ticket/run-outcome";
import { keyNames, useLiveRefresh } from "@/lib/live";
import { WorkflowChip } from "@/components/workflow-chip";
import { fieldTitles } from "@/components/workflows/fields";
import { useWorkflowDefinition } from "@/components/workflows/use-workflow";
import { useMessages } from "@/lib/i18n";
import { nextStep } from "@/lib/next-step";
import { changeRequestOf, changeRequestsOf } from "@/lib/neutral-names";
import { interpreterStatusWord } from "@/lib/statuses";

/** While an agent runs or a person is awaited, the journey is re-read: the map follows. */
function enMouvement(journey: WorkItemJourney | undefined): boolean {
  if (!journey || journey.closed) return false;
  return journey.steps.some(
    (s) =>
      !s.ended_at &&
      ["queued", "running", "waiting", "pending_approval", "approved"].includes(
        s.status,
      ),
  );
}

export default function WorkItemPage({
  params,
}: {
  params: Promise<{ slug: string; id: string }>;
}) {
  const { slug, id } = use(params);
  const queryClient = useQueryClient();
  const { t } = useMessages();
  const [erreurDeControle, setErreurDeControle] = useState<string | null>(null);
  // The artifact a fact of the card asked to open (ADR 0129): the tab is opened by mounting on it.
  const [artifactAsked, setArtifactAsked] = useState<{
    name: string;
    times: number;
  } | null>(null);
  // A client's draft the person took into the decision's form (ADR 0163); `times` remounts the form.
  const [taken, setTaken] = useState<{
    draft: DecisionDraft | null;
    times: number;
  }>({ draft: null, times: 0 });
  // Live (S59-08): what happens to the ticket refetches the page, decisions and runs included.
  useLiveRefresh(
    `/work-items/${encodeURIComponent(id)}/events/stream`,
    keyNames(id),
  );
  const item = useQuery({
    queryKey: ["item", id],
    queryFn: () => api.workItem(id),
  });
  // The timeline grows with the ticket: it is read a page at a time (ADR 0206), "More" asks for the next.
  const timeline = useInfiniteQuery({
    queryKey: ["timeline", id],
    queryFn: ({ pageParam }) =>
      api.timeline(id, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const timelineEntries = timeline.data?.pages.flatMap((page) => page.items);
  // The hand-off receipts (S25-04): who produced each step output, who read it, under which fingerprint.
  const passages = useQuery({
    queryKey: ["hand-offs", id],
    queryFn: () => api.handOffs(id),
  });
  const runs = useQuery({
    queryKey: ["runs", id],
    queryFn: () => api.runs(id),
  });
  // The tracker connector the bookkeeping writes through (ADR 0107 point 4).
  const connectors = useQuery({
    queryKey: ["connectors", slug],
    queryFn: () => api.connectors(slug),
  });
  // What the steps left, typed, stored, digest-checked (ADR 0049).
  const artifacts = useQuery({
    queryKey: ["artifacts", id],
    queryFn: () => api.artifacts(id),
  });
  const journey = useQuery({
    queryKey: ["journey", id],
    queryFn: () => api.journey(id),
    refetchInterval: (query) => (enMouvement(query.state.data) ? 4000 : false),
  });
  // The titles its workflow gives the request's fields (S55-14); unread, the names stand in.
  const workflow = useWorkflowDefinition(slug, item.data?.workflow_name);

  if (item.error) return <ErrorNote>{(item.error as Error).message}</ErrorNote>;
  if (!item.data) return <Empty>{t("project.item.loading")}</Empty>;
  const data = item.data;
  const tracker = (connectors.data ?? []).find(
    (connector) => connector.kind === "tracker",
  );
  const changeRequests = changeRequestsOf(data);
  const next = nextStep(data, journey.data, t);
  // The decision waiting would abandon the work item (#2401): the banner offers the replay first, and
  // the decision, abandon last and confirmed, stays in its card below.
  const givesUp =
    data.pending_request?.kind === "approval" &&
    data.pending_request.payload?.gives_up === true;
  // What a pull request's approval carries (S101-06): an approval's or a task's, never a question's.
  const pendingBrief = requestBriefOf(data.pending_request);

  async function control(action: string) {
    await api.action(id, action);
    await queryClient.invalidateQueries({ queryKey: ["item", id] });
  }

  return (
    <div className="space-y-4">
      <Breadcrumbs
        steps={[
          { href: `/p/${slug}/board`, label: t("project.item.board") },
          { label: data.tracker_key },
        ]}
      />
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1.5">
          <Heading as="h1" size="xl" data-verbatim>
            {data.title}
          </Heading>
          {/* Which workflow, in its colour, and where the ticket stands in it (S55-05). */}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {data.workflow_name && (
              <WorkflowChip
                name={data.workflow_name}
                version={data.workflow_version}
                href={`/p/${slug}/workflows/${encodeURIComponent(data.workflow_name)}`}
              />
            )}
            <StateBadge
              state={data.state}
              display={data.state_display}
              outcome={data.state_outcome}
            />
            <span className="font-mono text-ink-muted" data-verbatim>
              {data.tracker_key}
            </span>
            <ImportedBadge imported={data.imported} />
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CostChip
            costUsd={data.totals?.cost_usd}
            tokensIn={data.totals?.tokens_in}
          />
          {/* An ended ticket has nothing to pause or stop: its banner offers what is left to do. */}
          {!data.closed_at && (
            <Button
              onClick={() =>
                void control(data.paused ? "resume" : "pause").catch(
                  (cause: unknown) =>
                    setErreurDeControle(
                      cause instanceof Error
                        ? cause.message
                        : t("project.item.refused"),
                    ),
                )
              }
            >
              {data.paused ? t("item.resume") : t("item.pause")}
            </Button>
          )}
          {/* The stop asks why (ADR 0142 §3, §5): the reason is audited and cancels the run in flight with it. */}
          {!data.closed_at && (
            <StopWithReason
              question={t("project.item.stopQuestion")}
              confirm={t("project.item.stopConfirm")}
              action={async (reason) => {
                await api.stopWorkItem(id, reason);
                await queryClient.invalidateQueries({ queryKey: ["item", id] });
              }}
            />
          )}
          <ChangeWorkflow
            slug={slug}
            itemId={id}
            current={data.workflow_name}
            ended={Boolean(data.closed_at)}
            onDone={() =>
              Promise.all(
                [
                  ["item", id],
                  ["journey", id],
                  ["timeline", id],
                ].map((queryKey) =>
                  queryClient.invalidateQueries({ queryKey }),
                ),
              )
            }
          />
        </div>
      </div>

      <NextStepBanner
        step={next}
        action={
          next.action?.kind === "decide" && !givesUp ? (
            <a href="#decision" className={buttonClasses("accent", "sm")}>
              {next.action.label}
            </a>
          ) : next.action?.kind === "start" ? (
            <ConfirmedGesture
              ton="accent"
              question={t("item.startQuestion")}
              confirmer={t("item.start")}
              action={() => control("mark_agent_ready")}
            >
              {t("item.start")}
            </ConfirmedGesture>
          ) : next.action?.kind === "restart" ? (
            <ConfirmedGesture
              ton="accent"
              question={t("item.restartQuestion")}
              confirmer={t("item.restart")}
              action={() => control("mark_agent_ready")}
            >
              {t("item.restart")}
            </ConfirmedGesture>
          ) : next.action?.kind === "replay" ||
            parked(journey.data) ||
            givesUp ? (
            <ReplayStage
              workItemId={id}
              question={t("item.replayQuestion")}
              onDone={() =>
                queryClient.invalidateQueries({ queryKey: ["item", id] })
              }
            />
          ) : undefined
        }
      />

      <HeldByNote heldBy={data.held_by} />
      <WorkLocally itemKey={data.tracker_key || id} closed={!!data.state_outcome} />
      <PendingMigrationNote pending={data.pending_migration} />
      {erreurDeControle && <ErrorNote>{erreurDeControle}</ErrorNote>}
      {(data.failure ||
        (data.workflow_status &&
          ["FAILED", "TERMINATED", "TIMED_OUT"].includes(
            data.workflow_status,
          ))) && (
        <ErrorNote>
          <strong>{t("project.item.deadTitle")}</strong>{" "}
          {t("project.item.deadBody", {
            status: data.workflow_status
              ? ` (${interpreterStatusWord(data.workflow_status, t)})`
              : "",
            activity: data.failure?.activity
              ? t("project.item.deadIn", { activity: data.failure.activity })
              : "",
          })}
          {data.failure?.message && (
            <span className="mt-2 block font-mono text-xs">
              {data.failure.message}
            </span>
          )}
          {data.failure?.at && (
            <span className="mt-1 block text-xs">
              {relative(data.failure.at)}
            </span>
          )}
        </ErrorNote>
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="min-w-0 space-y-4 lg:col-span-2">
          {data.pending_request && (
            <Card
              title={t("project.item.decisionAwaited")}
              id="decision"
              className="scroll-mt-16 border-l-4 border-l-waiting"
            >
              {data.imported && (
                <p
                  className="mb-2 text-xs text-ink-muted"
                  data-testid="imported-decision"
                >
                  {t("project.item.importedDecision")}
                </p>
              )}
              {typeof data.pending_request.payload?.title === "string" && (
                <p
                  className="mb-2 text-sm font-medium"
                  data-testid="decision-title"
                >
                  {data.pending_request.payload.title}
                </p>
              )}
              {(data.pending_request.payload?.question ??
              data.pending_request.payload?.summary) ? (
                // Markdown, folded past a screenful — it was one raw paragraph (S55-05).
                <div className="mb-3" data-testid="decision-text">
                  <LongText
                    text={String(
                      data.pending_request.payload?.question ??
                        data.pending_request.payload?.summary,
                    )}
                  />
                </div>
              ) : null}
              {/* Who answers (ADR 0153): a person, a group, or a person first; an administrator reassigns. */}
              <RequestAssignee
                slug={slug}
                itemId={id}
                request={data.pending_request}
                onDone={() =>
                  queryClient.invalidateQueries({ queryKey: ["item", id] })
                }
              />
              {/* What the steps answered, for a pull request's approval (S101-06): risk, size, verdicts, suggestions. */}
              {pendingBrief && <ChangeBrief brief={pendingBrief} />}
              {/* What the agent proposes is read here, before deciding, not in the Artifacts card below. */}
              <div className="mb-3">
                <AgentProposal
                  slug={slug}
                  runs={runs.data}
                  prUrl={changeRequestOf(data)}
                />
              </div>
              {/* What the person's client prepared through the MCP door (ADR 0163): taken or discarded. */}
              {data.pending_request.draft && (
                <DecisionDraftCard
                  itemId={id}
                  requestId={data.pending_request.id}
                  draft={data.pending_request.draft}
                  onTake={(draft) =>
                    setTaken({ draft, times: taken.times + 1 })
                  }
                  onDone={() =>
                    queryClient.invalidateQueries({ queryKey: ["item", id] })
                  }
                />
              )}
              <DecisionBar
                key={`${data.pending_request.id}-${taken.times}`}
                itemId={id}
                kind={data.pending_request.kind}
                request={data.pending_request}
                taken={taken.draft}
                onDone={() =>
                  queryClient.invalidateQueries({ queryKey: ["item", id] })
                }
              />
            </Card>
          )}
          <RequestCard
            body={data.body_snapshot}
            fields={data.fields}
            titles={fieldTitles(workflow.data?.json?.metadata?.inputs)}
            slug={slug}
            self={data.tracker_key}
          />
        </div>
        <Card
          title={t("project.item.about")}
          data-testid="ticket-facts"
          className="self-start"
        >
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm">
            {/* Who carries it, and the gestures of ADR 0247 §11. */}
            <ResponsibleRow slug={slug} item={data} />
            {/* The work item's own columns (ADR 0129 §6): shown whatever its workflow declares. */}
            {data.size && (
              <>
                <dt className="text-ink-muted">{t("project.item.size")}</dt>
                <dd>
                  <LevelBadge
                    value={data.size}
                    levels={SIZE_LEVELS}
                    data-testid="ticket-size"
                  />
                </dd>
              </>
            )}
            {data.risk && (
              <>
                <dt className="text-ink-muted">{t("project.item.risk")}</dt>
                <dd>
                  <LevelBadge
                    value={data.risk}
                    levels={RISK_LEVELS}
                    data-testid="ticket-risk"
                  />
                </dd>
              </>
            )}
            {/* What the workflow's `artifacts:` block puts here (ADR 0129 §5). */}
            <ArtifactFacts
              facts={factsOf(groupArtifacts(artifacts.data ?? []))}
              onOpen={(name) => {
                setArtifactAsked((asked) => ({
                  name,
                  times: (asked?.times ?? 0) + 1,
                }));
                document.getElementById("artifacts")?.scrollIntoView();
              }}
            />
            <dt className="text-ink-muted">{t("project.item.filed")}</dt>
            <dd title={shortDate(data.created_at)}>
              {relative(data.created_at)}
            </dd>
            {data.closed_at && (
              <>
                <dt className="text-ink-muted">{t("project.item.closed")}</dt>
                <dd title={shortDate(data.closed_at)}>
                  {relative(data.closed_at)}
                </dd>
              </>
            )}
            <dt className="text-ink-muted">{t("project.item.spent")}</dt>
            <dd>
              {usd(data.totals?.cost_usd)}
              {data.estimate?.median_usd ? (
                <span className="text-ink-muted">
                  {" "}
                  {t("project.item.ofAbout", {
                    amount: usd(data.estimate.median_usd),
                  })}
                </span>
              ) : null}
            </dd>
            {data.url && (
              <>
                <dt className="text-ink-muted">{t("project.item.issue")}</dt>
                <dd className="min-w-0 truncate">
                  <a href={data.url} target="_blank" rel="noreferrer">
                    {data.tracker_key}
                  </a>
                </dd>
              </>
            )}
            <ScopeFacts slug={slug} item={data} />
            {(data.change_set?.length ?? 0) > 0 ? (
              <ChangeSet item={data} />
            ) : (
              changeRequests.length > 0 && (
                <>
                  <dt className="text-ink-muted">
                    {t("project.item.pullRequest")}
                  </dt>
                  <dd className="min-w-0">
                    <ul>
                      {changeRequests.map((url) => (
                        <li key={url} className="truncate">
                          <a href={url} target="_blank" rel="noreferrer">
                            {url.replace(/^https?:\/\//, "")}
                          </a>
                        </li>
                      ))}
                    </ul>
                  </dd>
                </>
              )
            )}
          </dl>
        </Card>
      </div>

      <Card title={t("project.item.journey")}>
        {journey.data ? (
          <JourneyMap
            journey={journey.data}
            slug={slug}
            itemId={id}
            decisionAnchor={data.pending_request ? "decision" : undefined}
            responsible={data.responsible}
            onDecided={() => {
              for (const queryKey of [["journey", id], ["item", id], ["me-pending"]])
                void queryClient.invalidateQueries({ queryKey });
            }}
          />
        ) : journey.error ? (
          <p className="text-sm text-ink-muted">
            {t("project.item.journeyUnreadable", {
              message: (journey.error as Error).message,
            })}
          </p>
        ) : (
          <Empty>{t("project.item.journeyLoading")}</Empty>
        )}
      </Card>

      <Heading as="h3" size="md" className="pt-2">
        {t("project.item.history")}
      </Heading>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card
          title={t("project.item.costPerStage")}
          className="lg:col-span-2"
          action={<Provenance de="observed" />}
        >
          <p
            className="mb-3 text-xs text-ink-muted"
            data-testid="cost-explained"
          >
            {t("project.item.costExplained")}
          </p>
          <div className="overflow-x-auto">
            <table>
              <thead>
                <tr>
                  <th>{t("project.item.stage")}</th>
                  <th>{t("project.item.backendModel")}</th>
                  <th className="text-right">{t("project.item.tokens")}</th>
                  <th className="text-right">{t("project.item.cost")}</th>
                  <th>{t("project.item.result")}</th>
                </tr>
              </thead>
              <tbody>
                {(runs.data ?? []).map((run) => (
                  <tr key={run.id}>
                    <td>
                      <Link
                        href={`/p/${slug}/runs/${run.id}`}
                        className="no-underline"
                      >
                        {run.stage_role} · {run.attempt}
                      </Link>
                      <ImportedBadge imported={run.imported} className="ml-2" />
                    </td>
                    <td className="text-xs text-ink-muted">
                      {run.backend} · {(run.model ?? "").split("/").pop()}
                    </td>
                    <td className="text-right font-mono text-xs">
                      {tokens(run.tokens?.tokens_in)} /{" "}
                      {tokens(run.tokens?.tokens_out)}
                    </td>
                    <td className="text-right">{usd(run.cost_usd)}</td>
                    <td className="max-w-96 text-xs">
                      <RunOutcomeChip run={run} />
                      <QueuedReason
                        status={run.status}
                        reason={run.queued_reason}
                        className="mt-1"
                      />
                      {run.result?.summary ? (
                        <p
                          className="mt-1 line-clamp-3 text-ink-muted"
                          title={run.result.summary}
                          data-verbatim
                        >
                          {run.result.summary}
                        </p>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {runs.data?.length === 0 && <Empty>{t("project.item.noRun")}</Empty>}
          <p className="mt-3 text-sm">
            {t("project.item.total", { amount: usd(data.totals?.cost_usd) })}
            {data.estimate?.median_usd ? (
              <span className="text-ink-muted">
                {" "}
                {t("project.item.estimated", {
                  median: usd(data.estimate.median_usd),
                  p80: usd(data.estimate.p80_usd),
                })}
                {data.estimate.over_p80 ? ` ${t("project.item.over")}` : ""}{" "}
                <Provenance de="inferred" />
              </span>
            ) : null}
          </p>
        </Card>

        <Card title={t("project.item.timeline")}>
          {/* A rail, and on it a dot per moment, in the colour of whoever acted (S24-04). */}
          <ol className="relative space-y-3 before:absolute before:top-2 before:bottom-2 before:left-[3.5px] before:w-px before:bg-line">
            {(timelineEntries ?? []).map((entry, index) => (
              <li key={`${entry.ts}-${index}`} className="relative pl-5">
                <Dot
                  tone={tonDActeur(entry.actor_kind ?? "system")}
                  size={8}
                  className="absolute top-1.5 left-0"
                />
                <p className="flex items-center gap-2 text-sm">
                  <ActorIcon
                    kind={entry.actor_kind ?? "system"}
                    name={entry.actor ?? undefined}
                    point={false}
                  />
                  <span>{entry.title}</span>
                </p>
                {entry.detail && (
                  <p className="text-xs text-ink-muted" data-verbatim>
                    {entry.detail}
                  </p>
                )}
                {entry.kind === "run" && <RunPhases phases={entry.phases} />}
                <p
                  className="font-mono text-xs text-ink-muted"
                  title={shortDate(entry.ts)}
                >
                  {relative(entry.ts)}
                  {entry.cost_usd ? ` · ${usd(entry.cost_usd)}` : ""}
                </p>
                {entry.via && (
                  <p
                    className="text-xs text-ink-muted"
                    data-testid="timeline-via"
                  >
                    {viaInWords(entry.via)}
                  </p>
                )}
              </li>
            ))}
          </ol>
          {timelineEntries?.length === 0 && (
            <Empty>{t("project.item.nothing")}</Empty>
          )}
          {timeline.hasNextPage && (
            <div className="mt-3">
              <Button
                size="sm"
                onClick={() => void timeline.fetchNextPage()}
                disabled={timeline.isFetchingNextPage}
              >
                {t("project.item.more")}
              </Button>
            </div>
          )}
          <ItemComment
            slug={slug}
            itemId={id}
            // A fan-out's child or an imported work item has no issue outside: the API says so (#3818).
            // Unread connectors: warn.
            external={
              !data.imported &&
              !data.comments_stay_here &&
              (tracker ? tracker.type !== "internal" : connectors.isError)
            }
          />
          <ReceivedMessages messages={data.received_messages} />
        </Card>
      </div>

      <TrackerCard
        slug={slug}
        tracker={tracker}
        initiatedBy={data.initiated_by}
        reporter={data.reporter}
        url={data.url}
        fields={data.fields}
      />

      {/* The files a person (or an application) handed to the work item (ADR 0201 §11). */}
      {(attachmentRule(workflow.data?.json?.metadata) !== null ||
        handedFiles(artifacts.data ?? []).length > 0) && (
        <Card id="files" title={t("project.item.files")}>
          <FilesCard
            itemId={id}
            artifacts={artifacts.data ?? []}
            rule={attachmentRule(workflow.data?.json?.metadata)}
            terminal={Boolean(data.closed_at)}
            onChanged={() =>
              void queryClient.invalidateQueries({
                queryKey: ["artifacts", id],
              })
            }
          />
        </Card>
      )}

      <DiscussionsAbout focus={{ kind: "work_item", ref: id }} />

      <Card
        id="artifacts"
        title={t("project.item.artifacts")}
        action={<Provenance de="observed" />}
      >
        {artifacts.error ? (
          <p className="text-sm text-ink-muted">
            {t("project.item.artifactsUnreadable", {
              message: (artifacts.error as Error).message,
            })}
          </p>
        ) : artifacts.data ? (
          <Artifacts
            key={artifactAsked?.times ?? 0}
            itemId={id}
            slug={slug}
            artifacts={artifacts.data}
            handOffs={passages.data ?? []}
            opened={artifactAsked?.name ?? null}
          />
        ) : (
          <Empty>{t("project.item.artifactsLoading")}</Empty>
        )}
      </Card>

      {(passages.data ?? []).length > 0 && (
        <Card
          title={t("project.item.handOffs")}
          action={<Provenance de="observed" />}
        >
          <Passages passages={passages.data ?? []} />
        </Card>
      )}
    </div>
  );
}

/** A run's outcome as a chip: done, or why it did not finish (S59-07). */
function RunOutcomeChip({ run }: { run: Parameters<typeof runOutcome>[0] }) {
  const { t } = useMessages();
  const { tone, label } = runOutcome(run, t);
  const colour =
    tone === "ok"
      ? "border-ok text-ok"
      : tone === "bad"
        ? "border-danger text-danger-text"
        : "border-line text-ink-muted";
  return (
    <span
      className={`inline-block rounded-pill border px-2 py-0.5 ${colour}`}
      data-testid="run-outcome"
    >
      {label}
    </span>
  );
}

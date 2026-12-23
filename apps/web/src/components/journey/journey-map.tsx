// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  createContext,
  type RefObject,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react";
import { buttonClasses, Disclosure, LEGENDE } from "@/components/ui";
import { KIND_COLOURS } from "@/components/workflows/map/layout";
import { EffortGauge } from "@/components/effort-gauge";
import { ProviderLogo, providerMark } from "@/components/provider-logo";
import { cn } from "@/lib/cn";
import { toSentenceCase, relative, shortDate, usd } from "@/lib/format";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { checksDetail } from "@/lib/checks";
import { evidenceValue } from "@/lib/neutral-names";
import type { WorkItemJourney } from "@/lib/types";
import { place, RADIUS, truncate, type Placement, type Point } from "./layout";
import { useReader, type Speed } from "./reader";
import {
  atInstant,
  phaseStart,
  type Step,
  type StepState,
  instants,
  type Instant,
  buildModel,
  type JourneyModel,
  narrate,
  outputsOf,
  type StepStatus,
  structure,
} from "./model";
import {
  SENT_BACK_COLOUR,
  STATUS_COLOUR as COLOUR,
  statusFill,
} from "./colours";
import { groupFor, humanUserLabel, responsibleName } from "@/lib/human-user";
import type { Responsible } from "@/lib/types";
import { StepPanel } from "./step-panel";
import { keepsSidePanel } from "@/components/side-panel";

const english: Translate = (key, values) => translate("en", key, values);

/** Who carries a step, in words, in a box's hidden description. */
const KIND_WORDS: Record<Step["kind"], MessageKey> = {
  agent: "workflow.stepPanel.kindAgent",
  human: "workflow.stepPanel.kindHuman",
  platform: "workflow.stepPanel.kindPlatform",
  train: "workflow.stepPanel.kindTrain",
  decision: "workflow.stepPanel.kindDecision",
};

/** What a status says, in so many words: colour never carries the meaning alone (a message key, ADR 0241). */
export const STATUS_LABEL: Record<StepStatus, MessageKey> = {
  upcoming: "workflow.journeyMap.statusUpcoming",
  running: "workflow.journeyMap.statusRunning",
  waiting: "workflow.journeyMap.statusWaiting",
  done: "workflow.journeyMap.statusDone",
  sent_back: "workflow.journeyMap.statusSentBack",
  failed: "workflow.journeyMap.statusFailed",
};

const STATUS_LEGEND: StepStatus[] = [
  "running",
  "waiting",
  "sent_back",
  "done",
  "failed",
];

const SPEEDS: Speed[] = [0.5, 1, 2];

/**
 * A work item's journey, animated (S22-02; review of 08/10: "dynamic, readable... and for every
 * agent one can see the logs and actions").
 *
 * The workflow's path snakes from left to right then from right to left; every box is a step
 * carried by an agent (circle), a person (circle and silhouette), the platform (square) or the
 * train (pill). What runs pulses, what waits for someone too, more slowly; a review that sends
 * back draws an orange arc and counts its rounds; a detour (review rework, CI repair) hangs under
 * its row. Live, the map follows the API; "Replay" plays the work item's life back event by
 * event, at the chosen speed, and a clicked phase jumps there. The replay player is folded under
 * "Replay this ticket" until asked for (S55-14): a clicked phase opens it, closing it goes back to
 * live. Clicking a box opens its panel: every attempt, what the agent did, its log.
 */
export function JourneyMap({
  journey,
  slug,
  itemId,
  initialWidth = 1100,
  onDecided,
  decisionAnchor,
  responsible,
}: {
  journey: WorkItemJourney;
  slug: string;
  itemId: string;
  initialWidth?: number;
  onDecided?: () => void;
  /** The page already shows the decision under this anchor: a waiting step leads there instead of
   * offering a second set of buttons (S55-05). */
  decisionAnchor?: string;
  /** The work item's responsible person: a step given to `{{ work_item.responsible }}` names them (ADR 0247 §9). */
  responsible?: Responsible | null;
}) {
  const { t } = useMessages();
  const model = useMemo(() => buildModel(journey, t), [journey, t]);
  const frames = useMemo(() => instants(journey), [journey]);
  const reader = useReader(frames.length);
  const at =
    reader.mode === "live"
      ? Number.POSITIVE_INFINITY
      : (frames[reader.index] ?? Number.POSITIVE_INFINITY);
  const instant = useMemo(
    () => atInstant(journey, model, at),
    [journey, model, at],
  );
  const [selected, setSelected] = useState<string | null>(null);
  const [frame, width] = useWidth(initialWidth);
  const placement = useMemo(() => place(model, width), [model, width]);
  const selectedStep = selected ? model.byId.get(selected) : undefined;
  const story =
    reader.mode === "replay" ? narrate(model, instant.latest, t) : "";
  // The player is folded until asked for (S55-14); a past moment is never shown with it folded.
  const [replayOpen, setReplayOpen] = useState(false);
  const goTo = (index: number) => {
    setReplayOpen(true);
    reader.goTo(index);
  };

  return (
    <WorkItemContext.Provider
      value={{ holder: responsibleName(responsible), project: slug }}
    >
      <section
        className="space-y-3"
        data-testid="journey"
        aria-label={t("workflow.journeyMap.journeyOf", {
          key: journey.tracker_key ?? t("workflow.journeyMap.theWorkItem"),
        })}
      >
        <Header journey={journey} model={model} instant={instant} />
        <Disclosure
          title={t("workflow.journeyMap.replayTitle")}
          summary={t("workflow.journeyMap.replaySummary")}
          open={replayOpen}
          onToggle={(open) => {
            setReplayOpen(open);
            if (!open) reader.live();
          }}
        >
          <ReaderBar reader={reader} frames={frames} story={story} />
        </Disclosure>
        <StatusLegend />
        {/* The step's panel lies over the page (S91-36): the map keeps its width, and its layout, while it is open. */}
        <div>
          <div ref={frame} className="min-w-0">
            <Diagram
              model={model}
              placement={placement}
              instant={instant}
              itemKey={journey.tracker_key ?? ""}
              selected={selected}
              onSelect={(id) => setSelected(id === selected ? null : id)}
            />
            <Exceptions model={model} instant={instant} />
          </div>
          {selectedStep && (
            <StepPanel
              step={selectedStep}
              state={instant.steps.get(selectedStep.id)!}
              process={journey.process.find((p) => p.id === selectedStep.id)}
              slug={slug}
              itemId={itemId}
              onClose={() => setSelected(null)}
              onDecided={onDecided}
              decisionAnchor={decisionAnchor}
            />
          )}
        </div>
        <Phases
          journey={journey}
          model={model}
          instant={instant}
          frames={frames}
          onGoTo={goTo}
        />
      </section>
    </WorkItemContext.Provider>
  );
}

const KIND_LEGEND: [Step["kind"], MessageKey][] = [
  ["agent", "workflow.journeyMap.legendAgent"],
  ["human", "workflow.journeyMap.legendHuman"],
  ["platform", "workflow.journeyMap.legendPlatform"],
  ["train", "workflow.journeyMap.legendTrain"],
];

/** A decision step (ADR 0121) is named in the legend only where the workflow has one. */
const DECISION_LEGEND: [Step["kind"], MessageKey] = [
  "decision",
  "workflow.journeyMap.legendDecision",
];

/**
 * A workflow's map, without a work item (S22-05; "the display is very linear, unlike the
 * screenshots"): the same snake as a work item's journey (loops as arcs, detours under their row,
 * one shape per carrier), but nothing moves: every box takes the colour of who carries it.
 * Clicking a box returns its transition identifier, which the editing page opens in its panel.
 */
export function SnakeMap({
  graph,
  process,
  initial,
  selected = null,
  onSelect,
  initialWidth = 1100,
  highlight,
  openItems,
}: {
  graph: WorkItemJourney["graph"];
  process: WorkItemJourney["process"];
  initial?: string | null;
  selected?: string | null;
  onSelect?: (transitionId: string) => void;
  initialWidth?: number;
  /** The boxes an artifact row lights up: who produces it, who reads it (S39-13). Decoration only. */
  highlight?: Map<string, "produces" | "reads"> | null;
  /** How many open work items wait in each state (S47-39), written after the state's name. */
  openItems?: Map<string, number> | null;
}) {
  const { t } = useMessages();
  const model = useMemo(
    () =>
      buildModel(
        { graph, process: process ?? [], initial: initial ?? null },
        t,
      ),
    [graph, process, initial, t],
  );
  const instant = useMemo(() => structure(model), [model]);
  const [frame, width] = useWidth(initialWidth);
  const placement = useMemo(() => place(model, width, true), [model, width]);
  return (
    <section
      className="space-y-3"
      data-testid="serpentine-map"
      aria-label={t("workflow.journeyMap.diagram")}
    >
      <ul
        className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted"
        aria-label={t("workflow.journeyMap.whoCarries")}
      >
        {[
          ...KIND_LEGEND,
          ...([...model.byId.values()].some((e) => e.kind === "decision")
            ? [DECISION_LEGEND]
            : []),
        ].map(([kind, label]) => (
          <li key={kind} className="inline-flex items-center gap-1.5">
            <span
              aria-hidden
              className="inline-block size-3 rounded-full border-2"
              style={{ borderColor: KIND_STROKE[kind] }}
            />
            {t(label)}
          </li>
        ))}
        <li className="inline-flex items-center gap-1.5">
          <span
            aria-hidden
            className="inline-block h-0.5 w-4 border-t-2 border-dashed border-line-strong"
          />
          {t("workflow.journeyMap.sentBackOrDetour")}
        </li>
      </ul>
      <div ref={frame} className="min-w-0">
        <Diagram
          model={model}
          placement={placement}
          instant={instant}
          itemKey=""
          selected={selected}
          onSelect={(id) => onSelect?.(id)}
          structural
          flow={highlight ?? undefined}
          openItems={openItems ?? undefined}
        />
        <Exceptions model={model} instant={instant} />
      </div>
    </section>
  );
}

/** The frame's width, followed: the map changes its number of columns, it does not overflow. */
function useWidth(initial: number): [RefObject<HTMLDivElement | null>, number] {
  const frame = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(initial);
  useEffect(() => {
    const element = frame.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      const measured = Math.floor(entry?.contentRect.width ?? 0);
      if (measured > 0) setWidth(measured);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [frame, width];
}

function Header({
  journey,
  model,
  instant,
}: {
  journey: WorkItemJourney;
  model: JourneyModel;
  instant: Instant;
}) {
  const { t } = useMessages();
  const cost = journey.steps.reduce((sum, s) => sum + (s.cost_usd ?? 0), 0);
  const activeSteps = model.steps
    .concat(model.detours.map((d) => d.step))
    .filter((e) => {
      const s = instant.steps.get(e.id)?.status;
      return s === "running" || s === "waiting";
    });
  return (
    <p
      className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm"
      data-testid="journey-now"
    >
      <span className="text-ink-muted" data-verbatim>
        {journey.workflow_name} v{journey.workflow_version}
      </span>
      <span>
        {t("workflow.journeyMap.nowIn")}{" "}
        <strong>{model.name(instant.state)}</strong>
        {activeSteps.length > 0 && (
          <span className="text-ink-muted">
            {" "}
            ·{" "}
            {activeSteps
              .map((e) =>
                instant.steps.get(e.id)?.status === "waiting"
                  ? t("workflow.journeyMap.awaited", { who: e.label })
                  : t("workflow.journeyMap.working", { who: e.label }),
              )
              .join(", ")}
          </span>
        )}
      </span>
      <span className="text-ink-muted">
        {t("workflow.journeyMap.spent", { cost: usd(cost) })}
      </span>
    </p>
  );
}

function ReaderBar({
  reader,
  frames,
  story,
}: {
  reader: ReturnType<typeof useReader>;
  frames: number[];
  story: string;
}) {
  const { t } = useMessages();
  const live = reader.mode === "live";
  const button = buttonClasses("secondary", "sm", "gap-1.5");
  return (
    <div className="space-y-2">
      <div
        className="flex flex-wrap items-center gap-2"
        role="toolbar"
        aria-label={t("workflow.journeyMap.replayJourney")}
      >
        {reader.playing ? (
          <button
            type="button"
            aria-label={t("workflow.journeyMap.pauseReplay")}
            className={buttonClasses("primary", "sm", "gap-1.5")}
            onClick={reader.pause}
          >
            <span aria-hidden>❚❚</span> {t("workflow.journeyMap.pause")}
          </button>
        ) : (
          <button
            type="button"
            className={buttonClasses("primary", "sm", "gap-1.5")}
            onClick={reader.play}
            disabled={frames.length === 0}
            aria-label={
              live
                ? t("workflow.journeyMap.replayJourney")
                : t("workflow.journeyMap.playReplay")
            }
          >
            <span aria-hidden>▶</span>{" "}
            {live
              ? t("workflow.journeyMap.replay")
              : t("workflow.journeyMap.play")}
          </button>
        )}
        <button
          type="button"
          className={button}
          onClick={reader.restart}
          disabled={frames.length === 0}
          aria-label={t("workflow.journeyMap.restartReplay")}
        >
          <span aria-hidden>↺</span> {t("workflow.journeyMap.restart")}
        </button>
        <span
          className="inline-flex overflow-hidden border border-line-strong"
          role="group"
          aria-label={t("workflow.journeyMap.speed")}
        >
          {SPEEDS.map((v) => (
            <button
              key={v}
              type="button"
              aria-pressed={reader.speed === v}
              className={cn(
                "h-7 px-2 font-mono text-xs pointer-coarse:min-h-11",
                reader.speed === v
                  ? "bg-primary-subtle text-primary-text"
                  : "text-ink-muted hover:text-ink",
              )}
              onClick={() => reader.setSpeed(v)}
            >
              {v}×
            </button>
          ))}
        </span>
        <button
          type="button"
          aria-pressed={live}
          className={cn(
            button,
            live &&
              "border-running-line bg-running-soft text-running-ink hover:bg-running-soft",
          )}
          onClick={reader.live}
          aria-label={t("workflow.journeyMap.liveFollow")}
        >
          <span
            aria-hidden
            className={cn(
              "inline-block size-1.5 rounded-full bg-current",
              live && "journey-pulse-dot",
            )}
          />
          {t("workflow.journeyMap.live")}
        </button>
        {!live && frames.length > 0 && (
          <label className="ml-1 inline-flex min-w-48 flex-1 items-center gap-2 text-xs text-ink-muted">
            <input
              type="range"
              min={0}
              max={frames.length - 1}
              value={reader.index}
              onChange={(event) => reader.goTo(Number(event.target.value))}
              className="flex-1 accent-[var(--tranibor-accent)]"
              aria-label={t("workflow.journeyMap.moment")}
            />
            <span
              className="whitespace-nowrap font-mono"
              data-testid="journey-moment"
            >
              {reader.index + 1} / {frames.length} ·{" "}
              {shortDate(new Date(frames[reader.index]!).toISOString())}
            </span>
          </label>
        )}
      </div>
      <p
        className={cn("min-h-5 text-sm", story ? "text-ink" : "text-ink-muted")}
        aria-live="polite"
        data-testid="journey-story"
      >
        {story || (live ? t("workflow.journeyMap.liveStory") : "")}
      </p>
    </div>
  );
}

/** What each status looks like: outside the folded player, it reads the map (S55-14). */
function StatusLegend() {
  const { t } = useMessages();
  return (
    <ul
      className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink-muted"
      aria-label={t("workflow.journeyMap.legend")}
    >
      {STATUS_LEGEND.map((status) => (
        <li key={status} className="inline-flex items-center gap-1.5">
          <StatusDot status={status} />
          {t(STATUS_LABEL[status])}
        </li>
      ))}
    </ul>
  );
}

/**
 * A status dot in the legend, drawn like the map's box (S23-12): a coloured stroke was not enough:
 * "in progress" (turquoise) and "done" (green) were mixed up. What lives wears a ring around it,
 * what runs is filled; what is done wears neither.
 */
function StatusDot({ status }: { status: StepStatus }) {
  const alive = status === "running" || status === "waiting";
  return (
    <span
      aria-hidden
      className="inline-flex size-4 shrink-0 items-center justify-center rounded-full border"
      style={{ borderColor: alive ? COLOUR[status] : "transparent" }}
    >
      <span
        className="size-2.5 rounded-full border-2"
        style={{
          borderColor: COLOUR[status],
          background: statusFill(status),
        }}
      />
    </span>
  );
}

function Diagram({
  model,
  placement,
  instant,
  itemKey,
  selected,
  onSelect,
  structural = false,
  flow,
  openItems,
}: {
  model: JourneyModel;
  placement: Placement;
  instant: Instant;
  itemKey: string;
  selected: string | null;
  onSelect: (id: string) => void;
  /** A workflow's map without a work item: every box takes the colour of who carries it (S22-05). */
  structural?: boolean;
  flow?: Map<string, "produces" | "reads">;
  openItems?: Map<string, number>;
}) {
  const { t } = useMessages();
  const allSteps = useMemo(
    () => [...model.steps, ...model.detours.map((d) => d.step)],
    [model],
  );
  const finished = instant.state === model.path.at(-1);
  // The arrow heads of the arcs: one for the taken arc (orange), one for the structure (grey).
  const arrowId = useId().replace(/:/g, "");
  return (
    <div className="overflow-x-auto">
      <div
        className="relative"
        style={{ height: placement.height, width: placement.width }}
        role="group"
        aria-label={t("workflow.journeyMap.path")}
      >
        <svg
          aria-hidden
          className="absolute inset-0 overflow-visible"
          width={placement.width}
          height={placement.height}
        >
          <defs>
            {(
              [
                ["taken", SENT_BACK_COLOUR],
                ["structure", "var(--tranibor-line-strong)"],
              ] as const
            ).map(([name, colour]) => (
              <marker
                key={name}
                id={`${arrowId}-${name}`}
                viewBox="0 0 10 10"
                refX={8}
                refY={5}
                markerWidth={7}
                markerHeight={7}
                orient="auto-start-reverse"
              >
                <path d="M 0 0 L 10 5 L 0 10 z" fill={colour} />
              </marker>
            ))}
          </defs>
          {placement.segments.map((segment, k) => {
            const active = instant.state === segment.state && !finished;
            const travelled = instant.visited.has(segment.state) && !active;
            const label = segment.label;
            return (
              <g
                key={`${segment.state}-${k}`}
                data-segment={segment.state}
                data-status={
                  active ? "active" : travelled ? "travelled" : "upcoming"
                }
              >
                <path
                  d={segment.d}
                  fill="none"
                  stroke={
                    active
                      ? COLOUR.running
                      : travelled
                        ? "var(--tranibor-ink-muted)"
                        : "var(--tranibor-line-strong)"
                  }
                  strokeWidth={active || travelled ? 3 : 2}
                  strokeLinecap="round"
                  // Once crossed, the stretch is drawn: `pathLength` brings its length to 1, the animation does the rest.
                  pathLength={active || travelled ? 1 : undefined}
                  strokeDasharray={active || travelled ? 1 : undefined}
                  className={cn(
                    "journey-stroke",
                    (active || travelled) && "journey-trace",
                  )}
                />
                {active && (
                  <circle
                    r={4.5}
                    fill={COLOUR.running}
                    className="journey-animated"
                  >
                    <animateMotion
                      dur="1.8s"
                      repeatCount="indefinite"
                      path={segment.d}
                    />
                  </circle>
                )}
                <text
                  stroke="var(--tranibor-surface)"
                  strokeWidth={4}
                  paintOrder="stroke"
                  x={label.x}
                  y={label.y}
                  textAnchor={label.anchor}
                  fontSize={11}
                  fontWeight={active ? 600 : 400}
                  fill={active ? COLOUR.running : "var(--tranibor-ink-muted)"}
                >
                  <title>{model.name(segment.state)}</title>
                  {truncate(
                    active
                      ? t("workflow.journeyMap.now", {
                          state: model.name(segment.state),
                        })
                      : openItems?.get(segment.state)
                        ? t("workflow.journeyMap.open", {
                            count: openItems.get(segment.state) ?? 0,
                            state: model.name(segment.state),
                          })
                        : model.name(segment.state),
                    label.maxWidth,
                  )}
                </text>
              </g>
            );
          })}
          {model.arcs.map((arc) => {
            const route = placement.arcs.get(arc.key);
            if (!route) return null;
            const taken = instant.arcs.get(arc.key) ?? {
              times: 0,
              latest: false,
            };
            return (
              <g key={arc.key} data-arc={arc.key} data-times={taken.times}>
                <path
                  d={route.d}
                  fill="none"
                  stroke={
                    taken.times > 0
                      ? SENT_BACK_COLOUR
                      : "var(--tranibor-line-strong)"
                  }
                  strokeWidth={taken.times > 0 ? 2.5 : 1.5}
                  strokeDasharray={taken.times > 0 ? undefined : "4 5"}
                  opacity={taken.times > 0 ? 1 : 0.55}
                  markerEnd={`url(#${arrowId}-${taken.times > 0 ? "taken" : "structure"})`}
                  className="journey-stroke"
                />
                {taken.latest && (
                  <circle
                    r={4}
                    fill={SENT_BACK_COLOUR}
                    className="journey-animated"
                  >
                    <animateMotion
                      dur="1.4s"
                      repeatCount="indefinite"
                      path={route.d}
                    />
                  </circle>
                )}
                {/* A workflow's map says why each dashed arc exists ("if rejected"); a work item's says
                    the ones it took. */}
                {((taken.times > 0 && arc.kind === "loop") ||
                  (structural && arc.kind !== "back")) && (
                  <text
                    stroke="var(--tranibor-surface)"
                    strokeWidth={4}
                    paintOrder="stroke"
                    x={route.label.x}
                    y={route.label.y}
                    textAnchor="middle"
                    fontSize={11}
                    fontWeight={600}
                    fill={
                      taken.times > 0
                        ? SENT_BACK_COLOUR
                        : "var(--tranibor-ink-muted)"
                    }
                    data-testid={`arc-label-${arc.key}`}
                  >
                    {arc.label}
                    {taken.times > 1 ? ` ×${taken.times}` : ""}
                  </text>
                )}
              </g>
            );
          })}
          <EndMark point={placement.start} />
          <EndMark point={placement.end} atteinte={finished} />
          {allSteps.map((step) => {
            const point = placement.steps.get(step.id);
            const state = instant.steps.get(step.id);
            if (!point || !state) return null;
            return (
              <Box
                key={step.id}
                step={step}
                state={state}
                point={point}
                chosen={selected === step.id}
                structural={structural}
              />
            );
          })}
        </svg>
        <Caption
          point={placement.start}
          width={placement.width / placement.columns}
          title={t("workflow.journeyMap.workItemIn")}
          subtitle={structural ? model.name(model.path[0] ?? "") : itemKey}
          offset={30}
        />
        <Caption
          point={placement.end}
          width={placement.width / placement.columns}
          title={
            finished
              ? `${model.name(model.path.at(-1) ?? "")} ✓`
              : model.name(model.path.at(-1) ?? "")
          }
          subtitle={t("workflow.journeyMap.endOfPath")}
          offset={30}
        />
        {allSteps.map((step) => {
          const point = placement.steps.get(step.id);
          const state = instant.steps.get(step.id);
          if (!point || !state) return null;
          return (
            <StepButton
              key={step.id}
              step={step}
              state={state}
              point={point}
              width={placement.pitch}
              chosen={selected === step.id}
              onSelect={() => onSelect(step.id)}
              structural={structural}
              flow={flow?.get(step.id)}
            />
          );
        })}
      </div>
    </div>
  );
}

function EndMark({
  point,
  atteinte = false,
}: {
  point: Point;
  atteinte?: boolean;
}) {
  return (
    <rect
      x={point.x - 3}
      y={point.y - 20}
      width={6}
      height={40}
      rx={3}
      fill={atteinte ? COLOUR.done : "var(--tranibor-ink-muted)"}
    />
  );
}

/**
 * A box's shape: an agent's circle, a person's silhouette, the platform's square, the train's
 * pill. Without a work item, the colour says who carries the step, the one of the list-view map:
 * plum for the agent, blue for the person, slate for the platform, green for the train.
 */
const KIND_STROKE: Record<Step["kind"], string> = {
  agent: KIND_COLOURS.agent.border,
  human: KIND_COLOURS.human.border,
  platform: KIND_COLOURS.platform.border,
  train: KIND_COLOURS.train.border,
  decision: KIND_COLOURS.decision.border,
};

function Box({
  step,
  state,
  point,
  chosen,
  structural = false,
}: {
  step: Step;
  state: StepState;
  point: Point;
  chosen: boolean;
  structural?: boolean;
}) {
  const colour = structural ? KIND_STROKE[step.kind] : COLOUR[state.status];
  const alive = state.status === "running" || state.status === "waiting";
  const filled = structural || state.status !== "upcoming";
  const fill = structural
    ? "var(--tranibor-surface)"
    : statusFill(state.status);
  const { x, y } = point;
  return (
    <g data-step={step.id} data-status={state.status}>
      {alive && (
        <circle
          cx={x}
          cy={y}
          r={RADIUS + 4}
          fill="none"
          stroke={colour}
          strokeWidth={2}
          className={
            state.status === "waiting" ? "journey-pulse-slow" : "journey-pulse"
          }
        />
      )}
      {chosen && (
        <circle
          cx={x}
          cy={y}
          r={RADIUS + 7}
          fill="none"
          stroke="var(--tranibor-focus)"
          strokeWidth={2}
        />
      )}
      {step.kind === "platform" ? (
        <rect
          x={x - RADIUS + 1}
          y={y - RADIUS + 1}
          width={2 * RADIUS - 2}
          height={2 * RADIUS - 2}
          rx={5}
          fill={fill}
          stroke={colour}
          strokeWidth={3}
          className="journey-shape"
        />
      ) : step.kind === "decision" ? (
        // A decision is a diamond, the shape a flowchart gives a question (ADR 0121).
        <polygon
          points={`${x},${y - RADIUS - 2} ${x + RADIUS + 2},${y} ${x},${y + RADIUS + 2} ${x - RADIUS - 2},${y}`}
          fill={fill}
          stroke={colour}
          strokeWidth={3}
          strokeLinejoin="round"
          className="journey-shape"
        />
      ) : step.kind === "train" ? (
        <rect
          x={x - RADIUS - 7}
          y={y - RADIUS + 2}
          width={2 * RADIUS + 14}
          height={2 * RADIUS - 4}
          rx={RADIUS - 2}
          fill={fill}
          stroke={colour}
          strokeWidth={3}
          className="journey-shape"
        />
      ) : (
        <circle
          cx={x}
          cy={y}
          r={RADIUS}
          fill={fill}
          stroke={colour}
          strokeWidth={3}
          className="journey-shape"
        />
      )}
      {step.kind === "human" ? (
        <g fill={filled ? colour : "var(--tranibor-ink-muted)"}>
          <circle cx={x} cy={y - 3.5} r={3.4} />
          <path
            d={`M ${x - 6.5} ${y + 7} Q ${x} ${y - 1.5} ${x + 6.5} ${y + 7} Z`}
          />
        </g>
      ) : step.kind === "train" ? (
        <g fill={filled ? colour : "var(--tranibor-ink-muted)"}>
          {[-7, 0, 7].map((dx) => (
            <circle key={dx} cx={x + dx} cy={y} r={2.2} />
          ))}
        </g>
      ) : (
        filled && <circle cx={x} cy={y} r={5} fill={colour} />
      )}
    </g>
  );
}

function Caption({
  point,
  width,
  title,
  subtitle,
  offset,
}: {
  point: Point;
  width: number;
  title: string;
  subtitle: string;
  offset: number;
}) {
  return (
    <div
      className="pointer-events-none absolute text-center"
      style={{
        left: point.x - width / 2,
        top: point.y + offset,
        width: width,
      }}
    >
      <p className="mx-auto line-clamp-2 w-fit max-w-full break-words bg-surface px-1 text-[13px] leading-4 font-semibold text-ink">
        {title}
      </p>
      <p className="mx-auto mt-0.5 w-fit max-w-full truncate bg-surface px-1 text-xs text-ink-muted">
        {subtitle}
      </p>
    </div>
  );
}

/** What a box says under it: the running attempt, the verdict, the evidence, who decided. */
/** The roles whose step is to test: their box says what the tests found, whether or not they changed code. */
const TESTING_ROLES: ReadonlySet<string> = new Set(["verify", "test", "verify_prod", "qa"]);

/**
 * Whether a box says how many tests ran (#3242): under a step that changed code (`diff_files > 0`), or one
 * whose role is to test. The runner runs the repository's checks after every step, so a triage, a
 * specification or a plan that wrote nothing carries the count of the tests already on the branch: under
 * its box, "39 tests pass" read as "the triager tested something". Such a box says nothing of tests.
 */
export function saysItsTests(
  role: string | null | undefined,
  evidence: Record<string, unknown>,
): boolean {
  if (role && TESTING_ROLES.has(role)) return true;
  const changed = evidenceValue(evidence, "diff_files");
  return typeof changed === "number" && changed > 0;
}

const CI_OF_UNRUN: Record<string, MessageKey | undefined> = {
  waiting: "workflow.journeyMap.unrunWaitingCi",
  green: "workflow.journeyMap.unrunCiGreen",
  red: "workflow.journeyMap.unrunCiRed",
};

function detailOf(
  step: Step,
  state: StepState,
  structural: boolean,
  t: Translate,
): string | null {
  const last = state.attempts.at(-1);
  const evidence = (last?.evidence ?? {}) as Record<string, unknown>;
  // Tests the declared command found and could not run here (ADR 0312 §1): the step is partial, not ✓.
  const notRun = Number(evidenceValue(evidence, "tests_not_run") ?? 0);
  // What the pull request's CI says of them, when the step waited for it (ADR 0312, S99-05).
  const ci = notRun > 0 ? CI_OF_UNRUN[String(evidence.unrun_tests_ci)] : undefined;
  if (ci && (!state.verdict || state.verdict === "approve"))
    return t(ci, { notRun });
  if (state.verdict)
    return state.verdict === "approve"
      ? notRun > 0
        ? t("workflow.journeyMap.approvedPartial", { notRun })
        : t("workflow.journeyMap.approvedTick")
      : state.verdict.replace(/_/g, " ");
  // What the step checked (ADR 0316), whoever checked it: the worst first.
  const checks = checksDetail(evidence, t);
  if (checks) return checks;
  // A result that lists no checks, written before ADR 0316 or by an agent that checked nothing: its test
  // count only where the step changed code or tested (#3242).
  const testsRun = evidenceValue(evidence, "tests_run");
  if (
    !Array.isArray(evidence.checks) &&
    typeof testsRun === "number" &&
    saysItsTests(last?.role, evidence)
  ) {
    const failures = Number(evidenceValue(evidence, "tests_failed") ?? 0);
    if (failures > 0)
      return t("workflow.journeyMap.testsFail", { failures, run: testsRun });
    return notRun > 0
      ? t("workflow.journeyMap.testsPartial", { run: testsRun, notRun })
      : t("workflow.journeyMap.testsPass", { run: testsRun });
  }
  if (step.kind === "human") {
    if (state.status === "waiting" && last?.due_at)
      return t("workflow.journeyMap.due", { when: relative(last.due_at) });
    if (last?.decided_by)
      return t("workflow.journeyMap.statusBy", {
        status: last.status,
        who: last.decided_by.split("@")[0] ?? "",
      });
  }
  if (step.kind === "train" && last)
    return last.decided_by
      ? t("workflow.journeyMap.approvedBy", {
          who: last.decided_by.split("@")[0] ?? "",
        })
      : last.status;
  if (step.kind === "platform" && step.gates.length) {
    // A workflow's map has no work item: nothing is met or unmet yet, and empty boxes read as failures.
    if (structural)
      return t("workflow.journeyMap.waitsFor", {
        gates: step.gates.map((g) => g.replace(/_/g, " ")).join(", "),
      });
    const tick = state.status === "done" ? "☑" : "☐";
    return step.gates.map((g) => `${tick} ${g.replace(/_/g, " ")}`).join("  ");
  }
  return null;
}

export function roundOf(
  step: Step,
  state: StepState,
  t: Translate = english,
): string | null {
  if (state.rounds < 2) return null;
  // The limit is per pass: a person who answers starts the step again, so the rounds of the whole
  // ticket can exceed it ("round 5 of 2" read as a bug). Past the limit, say so instead (S59-07).
  if (state.status === "done")
    return state.verdict === "approve" || step.kind === "human"
      ? t("workflow.journeyMap.approvedInRound", { round: state.rounds })
      : t("workflow.journeyMap.passedInRound", { round: state.rounds });
  if (!step.maxRounds)
    return t("workflow.journeyMap.round", { round: state.rounds });
  return state.rounds <= step.maxRounds
    ? t("workflow.journeyMap.roundOf", {
        round: state.rounds,
        max: step.maxRounds,
      })
    : t("workflow.journeyMap.roundPast", {
        round: state.rounds,
        max: step.maxRounds,
      });
}

/** The space kept between two neighbouring cards. */
const CARD_GAP = 10;

function StepButton({
  step,
  state,
  point,
  width,
  chosen,
  onSelect,
  structural = false,
  flow,
}: {
  step: Step;
  state: StepState;
  point: Point;
  width: number;
  chosen: boolean;
  onSelect: () => void;
  structural?: boolean;
  flow?: "produces" | "reads";
}) {
  const { t } = useMessages();
  const detail = detailOf(step, state, structural, t);
  const outputs = structural ? outputsOf(step) : null;
  const round = roundOf(step, state, t);
  const kind = t(KIND_WORDS[step.kind]);
  // The visible text names the button, so a voice user can say it (axe `label-content-name-mismatch`);
  // what the box only shows by its colour, or not at all, goes in a hidden description.
  const description = [
    kind,
    step.facts.model
      ? t("workflow.journeyMap.model", { model: step.facts.model })
      : null,
    step.kind === "agent" && step.facts.effort && step.facts.effort !== "auto"
      ? t("workflow.journeyMap.effortFact", { effort: step.facts.effort })
      : null,
    structural ? null : t(STATUS_LABEL[state.status]),
    state.attempts.length === 1
      ? t("workflow.journeyMap.attemptsOne", { count: state.attempts.length })
      : t("workflow.journeyMap.attemptsMany", { count: state.attempts.length }),
  ]
    .filter(Boolean)
    .join(" — ");
  const descriptionId = useId();
  return (
    <button
      type="button"
      data-testid={`step-${step.id}`}
      data-status={state.status}
      data-verbatim
      data-flow={flow}
      aria-describedby={descriptionId}
      aria-pressed={chosen}
      title={step.sentence?.replaceAll("`", "") ?? undefined}
      // It opens, switches or closes the step's panel by itself: a press on it is not a press outside the panel.
      {...keepsSidePanel}
      onClick={onSelect}
      className={cn(
        "group raised absolute flex flex-col items-center border border-t-[3px] border-line bg-surface px-1 pb-1 text-center focus-visible:outline-2 focus-visible:outline-offset-2",
        chosen && "border-line-strong",
        flow === "produces" && "outline-2 outline-offset-2 outline-agent-line",
        flow === "reads" &&
          "outline-2 outline-dashed outline-offset-2 outline-line-strong",
      )}
      style={{
        left: point.x - (width - CARD_GAP) / 2,
        top: point.y + RADIUS + 6,
        width: width - CARD_GAP,
        borderTopColor: KIND_STROKE[step.kind],
      }}
    >
      <StepFacts step={step} />
      <span id={descriptionId} hidden>
        {description}
      </span>
      <span className="mx-auto line-clamp-2 block w-fit max-w-full break-words bg-surface px-1 text-[13px] leading-4 font-semibold text-ink group-hover:underline">
        {step.label}
      </span>
      <span className="mx-auto mt-0.5 line-clamp-2 block w-fit max-w-full break-words bg-surface px-1 text-xs leading-4 text-ink-muted">
        {step.action}
      </span>
      {outputs && (
        <span
          data-testid={`outputs-${step.id}`}
          className="mx-auto mt-0.5 line-clamp-2 block w-fit max-w-full break-words bg-surface px-1 text-[11px] leading-4 text-ink-muted"
        >
          {outputs}
        </span>
      )}
      {(round || detail) && (
        <span className="mx-auto mt-0.5 flex w-fit max-w-full flex-wrap items-center justify-center gap-1 bg-surface px-1 text-xs leading-4">
          {round && (
            <span
              data-testid={`tour-${step.id}`}
              className={cn(
                "whitespace-nowrap rounded-pill border px-1.5 text-[11px] font-medium",
                state.status === "done"
                  ? "border-succeeded-line bg-succeeded-soft text-succeeded-ink"
                  : "border-retrying-line bg-retrying-soft text-retrying-ink",
              )}
            >
              {toSentenceCase(round)}
            </span>
          )}
          {detail && (
            <span
              className={cn(
                "min-w-0 truncate",
                state.status === "failed" || /fail|✗/.test(detail)
                  ? "text-failed-ink"
                  : state.status === "sent_back" || /changes/.test(detail)
                    ? "text-retrying-ink"
                    : state.status === "done"
                      ? "text-succeeded-ink"
                      : "text-ink-muted",
              )}
            >
              {detail}
            </span>
          )}
        </span>
      )}
    </button>
  );
}

/**
 * What a step card resolves for one work item, as the API does (null on a workflow's own map): the name of
 * its responsible person, for the steps given to `{{ work_item.responsible }}`, and its project's slug, for a
 * group written `{project}-maintainers`.
 */
const WorkItemContext = createContext<{
  holder: string | null;
  project: string | null;
}>({ holder: null, project: null });

/**
 * What a step's card says of who acts and how (S91-16, D8), the top of the card under its kind's colour: an
 * agent with its model, the mark of the model's provider and its effort; a person with their group and delay;
 * a decision with what it answers and its model; the platform and the train with their name. A fact the
 * workflow does not give is left out, never guessed.
 */
function StepFacts({ step }: { step: Step }) {
  const { t } = useMessages();
  const { holder, project } = useContext(WorkItemContext);
  const { facts } = step;
  const kind = t(
    (
      {
        agent: "workflow.journeyMap.legendAgent",
        human: "workflow.journeyMap.legendHuman",
        platform: "workflow.journeyMap.legendPlatform",
        train: "workflow.journeyMap.legendTrain",
        decision: "workflow.journeyMap.legendDecision",
      } as const
    )[step.kind],
  );
  const who =
    step.kind === "human"
      ? [
          facts.user
            ? humanUserLabel(facts.user, t, holder)
            : facts.group && groupFor(facts.group, project),
          facts.slaHours
            ? t("workflow.journeyMap.within", { hours: facts.slaHours })
            : null,
        ]
          .filter(Boolean)
          .join(", ")
      : step.kind === "decision" && facts.decides.length > 0
        ? t("workflow.journeyMap.decides", { what: facts.decides.join(", ") })
        : null;
  return (
    <span
      aria-hidden
      data-testid={`facts-${step.id}`}
      data-kind={step.kind}
      className="mb-1 flex w-full flex-col items-center gap-0.5 text-[11px] leading-4"
    >
      <span
        className={cn(LEGENDE, "font-semibold")}
        style={{ color: KIND_COLOURS[step.kind].text }}
      >
        {kind}
      </span>
      {(step.kind === "agent" || step.kind === "decision") && facts.model && (
        <span
          className="flex max-w-full items-center gap-1 text-ink"
          title={facts.model}
        >
          <StepMark model={facts.model} provider={facts.provider} />
          <span data-testid={`model-${step.id}`} className="min-w-0 truncate">
            {shortModel(facts.model)}
          </span>
        </span>
      )}
      {step.kind === "agent" && facts.effort && (
        <EffortGauge
          effort={facts.effort}
          label="effort"
          testId={`effort-${step.id}`}
        />
      )}
      {who && <span className="max-w-full truncate text-ink-muted">{who}</span>}
    </span>
  );
}

/**
 * The provider's mark on a card. The API resolved the provider with the step, so no catalogue read is made
 * here (a map drawn in a test, a share page or a replay holds no session); a model whose provider is not
 * known and whose name says nothing gets no mark.
 */
function StepMark({
  model,
  provider,
}: {
  model: string;
  provider: string | null;
}) {
  const named =
    provider ?? (model.includes("/") ? model.split("/", 1)[0]! : null);
  return named && providerMark(named)?.mark ? (
    <ProviderLogo provider={named} size="sm" />
  ) : null;
}

/** `anthropic/claude-sonnet-4-6` on a card: the part after the provider. */
export function shortModel(model: string): string {
  return model.includes("/") ? model.slice(model.indexOf("/") + 1) : model;
}

function Exceptions({
  model,
  instant,
}: {
  model: JourneyModel;
  instant: Instant;
}) {
  const { t } = useMessages();
  if (model.exceptions.length === 0) return null;
  return (
    <div
      className="mt-2 flex flex-wrap items-center gap-2 text-xs text-ink-muted"
      data-testid="journey-exceptions"
    >
      <span>{t("workflow.journeyMap.whenWrong")}</span>
      {model.exceptions.map((exception) => {
        const here = instant.state === exception.id;
        const gone = instant.visited.has(exception.id);
        return (
          <span
            key={exception.id}
            data-status={here ? "active" : gone ? "past" : "upcoming"}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-pill border px-2 py-0.5",
              here
                ? "border-running-line bg-running-soft font-medium text-running-ink"
                : gone
                  ? "border-retrying-line bg-retrying-soft text-retrying-ink"
                  : "border-line text-ink-muted",
            )}
          >
            {here && (
              <span
                aria-hidden
                className="journey-pulse-dot inline-block size-1.5 rounded-full bg-current"
              />
            )}
            {exception.display}
            {here
              ? t("workflow.journeyMap.hereNow")
              : gone
                ? t("workflow.journeyMap.wentThrough")
                : ""}
          </span>
        );
      })}
    </div>
  );
}

function Phases({
  journey,
  model,
  instant,
  frames,
  onGoTo,
}: {
  journey: WorkItemJourney;
  model: JourneyModel;
  instant: Instant;
  frames: number[];
  onGoTo: (index: number) => void;
}) {
  const { t } = useMessages();
  return (
    <nav
      aria-label={t("workflow.journeyMap.stages")}
      className="flex flex-wrap items-center gap-2 border-t border-line pt-3"
    >
      <ol className="flex flex-wrap gap-2">
        {model.phases.map((phase, i) => {
          const statuses = phase.steps.map(
            (id) => instant.steps.get(id)?.status,
          );
          const done = statuses.every((s) => s === "done");
          const current = instant.phase === i && !done;
          const start = phaseStart(journey, model, phase);
          const index =
            start === null ? -1 : frames.findIndex((at) => at >= start);
          return (
            <li key={phase.key}>
              <button
                type="button"
                disabled={index < 0}
                aria-current={current ? "step" : undefined}
                onClick={() => onGoTo(index)}
                data-testid={`phase-${i}`}
                className={cn(
                  "inline-flex items-center gap-2 rounded-pill border px-2.5 py-1 text-xs transition-colors disabled:cursor-not-allowed disabled:opacity-50",
                  current
                    ? "border-running-line text-ink"
                    : "border-line text-ink-muted hover:text-ink",
                )}
              >
                <span
                  aria-hidden
                  className={cn(
                    "inline-flex size-5 items-center justify-center rounded-full font-mono text-[11px]",
                    done
                      ? "bg-succeeded-soft text-succeeded-ink"
                      : current
                        ? "bg-running-soft text-running-ink"
                        : "bg-surface-sunken text-ink-muted",
                  )}
                >
                  {i + 1}
                </span>
                {phase.label}
                <span className="sr-only">
                  {done
                    ? t("workflow.journeyMap.phaseDone")
                    : current
                      ? t("workflow.journeyMap.phaseCurrent")
                      : ""}
                </span>
              </button>
            </li>
          );
        })}
      </ol>
      <span className="text-xs text-ink-muted">
        {t("workflow.journeyMap.clickStage")}
      </span>
    </nav>
  );
}

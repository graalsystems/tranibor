// SPDX-License-Identifier: Apache-2.0
// The French rendering of the workflow, journey, live, ticket, action and procedure screens (ADR 0241). The
// expected texts are read from the French catalogue, so that no French is written here (ADR 0098), and each
// is checked to differ from the English.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InDoubt } from "@/components/actions/in-doubt";
import { Status, propose } from "@/components/actions/status";
import { JourneyMap } from "@/components/journey/journey-map";
import { Summary, Ticker } from "@/components/live/live-kit";
import { FilesCard } from "@/components/ticket/files-card";
import { RequestCard } from "@/components/ticket/request-card";
import { runOutcome } from "@/components/ticket/run-outcome";
import { ArtifactFlowCard } from "@/components/workflows/artifact-flow";
import { timingSentence } from "@/components/workflows/timing";
import { api } from "@/lib/api";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import type { Action, ArtifactFlow, ProcessStep } from "@/lib/types";
import { runAccess, runDiff, runEvents } from "@/mocks/data";
import devComplex from "@/mocks/dev-complex.json";
import { journeyInProgress } from "@/mocks/journey";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      attachWorkItemFiles: vi.fn(),
      runEvents: vi.fn(),
      runAccess: vi.fn(),
      runDiff: vi.fn(),
      decide: vi.fn(),
    },
  };
});
// The SSE stream of a running run: nothing live here, the stored log is enough.
vi.mock("@/lib/sse", () => ({
  useEventStream: () => ({ events: [], connected: false, error: null }),
}));

type Key = keyof typeof en;
const french = (key: Key, values?: Record<string, string | number>) =>
  translate("fr", key, values);
const english = (key: Key, values?: Record<string, string | number>) =>
  translate("en", key, values);
/** The French text of a key, checked to be a translation and not the English repeated. */
const translated = (key: Key, values?: Record<string, string | number>) => {
  expect(french(key, values)).not.toBe(english(key, values));
  return french(key, values);
};

beforeEach(() => window.localStorage.setItem(LOCALE_KEY, "fr"));
afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the workflow screens in French (ADR 0241)", () => {
  it("translates the keys of the area, but for the few that read the same in French", () => {
    const keys = (Object.keys(en) as Key[]).filter((key) =>
      key.startsWith("workflow."),
    );
    expect(keys.length).toBeGreaterThan(600);
    const repeated = keys.filter((key) => french(key) === english(key));
    // Product words, units and codes that French writes the same way: a short, known list.
    expect(repeated.length).toBeLessThan(25);
  });

  it("writes a ticket's request and its files in French", () => {
    render(
      <>
        <RequestCard
          body="Steel brackets for the line."
          fields={{ urgent: true }}
        />
        <FilesCard
          itemId="w1"
          artifacts={[]}
          rule={{ accept: ["pdf"], min: 0, max: 5 }}
          terminal={false}
          onChanged={vi.fn()}
        />
      </>,
    );
    expect(
      screen.getByText(translated("workflow.request.title")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(translated("workflow.request.yes")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(translated("workflow.files.none")),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: translated("workflow.files.add") }),
    ).toBeInTheDocument();
    expect(screen.queryByText("The request")).toBeNull();
  });

  it("says an action in doubt, its status and who proposed it in French", () => {
    const action = {
      id: "a1",
      status: "in_doubt",
      journal: [],
      result: {
        in_doubt: {
          sent: [
            {
              outpost: "factory-floor",
              endpoint: "tracker",
              operation: "update_issue",
              instance_id: "instance-7",
              claimed_at: null,
            },
          ],
        },
      },
    } as unknown as Action;
    render(
      <>
        <InDoubt action={action} />
        <Status statut="pending_approval" />
      </>,
    );
    expect(
      screen.getByText(translated("workflow.inDoubt.title")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(translated("workflow.inDoubt.whatToDo")),
    ).toBeInTheDocument();
    expect(screen.getByTestId("in-doubt-sent").textContent).toContain(
      translated("workflow.inDoubt.unknownTime"),
    );
    expect(
      screen.getByText(translated("workflow.status.pendingApproval")),
    ).toBeInTheDocument();
    expect(
      propose({ kind: "agent", id: "agent:buyer" }, (key, values) =>
        french(key, values),
      ),
    ).toBe(translated("workflow.status.byAgent", { agent: "buyer" }));
  });

  it("draws a workflow's artifacts and its live summary in French", () => {
    const flow = { cards: [], lanes: [], ticker: [] } as unknown as Parameters<
      typeof Summary
    >[0]["flow"];
    render(
      <>
        <ArtifactFlowCard
          artifacts={devComplex.graph.artifacts as unknown as ArtifactFlow[]}
          steps={devComplex.process as unknown as ProcessStep[]}
          onHighlight={() => {}}
        />
        <Summary flow={flow} spent={null} wall={false} />
        <Ticker entries={[]} lanes={[]} wall={false} />
      </>,
    );
    const table = screen.getByRole("table", {
      name: translated("workflow.artifacts.title"),
    });
    expect(
      within(table).getByText(translated("workflow.artifacts.producedBy")),
    ).toBeInTheDocument();
    expect(screen.getByTestId("artifact-row-spec_markdown")).toHaveTextContent(
      translated("workflow.artifacts.context"),
    );
    expect(
      screen.getByRole("log", {
        name: translated("workflow.live.latestEvents"),
      }),
    ).toHaveTextContent(translated("workflow.live.waitingFirst"));
    expect(screen.getByTestId("live-summary").getAttribute("aria-label")).toBe(
      translated("workflow.live.summary"),
    );
  });

  it("tells a work item's journey in French", async () => {
    const NOW = Date.parse("2026-10-08T12:00:00Z");
    vi.mocked(api.runEvents).mockResolvedValue(runEvents);
    vi.mocked(api.runAccess).mockResolvedValue(runAccess);
    vi.mocked(api.runDiff).mockResolvedValue(runDiff as never);
    const journey = journeyInProgress(NOW);
    render(
      <QueryClientProvider
        client={
          new QueryClient({ defaultOptions: { queries: { retry: false } } })
        }
      >
        <JourneyMap
          journey={journey}
          slug="billing-api"
          itemId={journey.work_item_id}
        />
      </QueryClientProvider>,
    );
    expect(
      await screen.findByText(translated("workflow.journeyMap.replayTitle")),
    ).toBeInTheDocument();
    expect(screen.getByTestId("journey-now")).toHaveTextContent(
      translated("workflow.journeyMap.nowIn"),
    );
    expect(
      screen.getByRole("list", {
        name: translated("workflow.journeyMap.legend"),
      }),
    ).toHaveTextContent(translated("workflow.journeyMap.statusRunning"));
    expect(
      screen.getByRole("navigation", {
        name: translated("workflow.journeyMap.stages"),
      }),
    ).toHaveTextContent(translated("workflow.journeyMap.clickStage"));
  });

  it("gives the pure sentences a translator, English by default", () => {
    const fr = (key: Key, values?: Record<string, string | number>) =>
      french(key, values);
    expect(
      runOutcome({ status: "failed", result: { reason: "budget" } }, fr).label,
    ).toBe(translated("workflow.runOutcome.budget"));
    expect(
      runOutcome({ status: "failed", result: { reason: "budget" } }).label,
    ).toBe(english("workflow.runOutcome.budget"));
    expect(timingSentence({ actorType: "agent", timeoutHours: 4 }, fr)).toBe(
      translated("workflow.timing.nothingWaits", { hours: 4 }),
    );
  });
});

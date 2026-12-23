// SPDX-License-Identifier: Apache-2.0
// A step that could not run every test says so (ADR 0312 §1, issue #3246): the map reads partial, not ✓.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { EvidencePanel } from "@/components/evidence";
import { JourneyMap } from "@/components/journey/journey-map";
import { api } from "@/lib/api";
import type { WorkItemJourney } from "@/lib/types";
import { runAccess, runDiff, runEvents } from "@/mocks/data";
import { journeyInProgress } from "@/mocks/journey";

vi.mock("@/lib/api", async (importOriginal) => {
  const reel = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...reel,
    api: {
      ...reel.api,
      runEvents: vi.fn(),
      runAccess: vi.fn(),
      runDiff: vi.fn(),
      decide: vi.fn(),
    },
  };
});
vi.mock("@/lib/session", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/session")>()),
  useSession: () => ({ org: "acme" }),
}));
vi.mock("@/lib/sse", () => ({
  useEventStream: () => ({ events: [], connected: false, error: null }),
}));

const NOW = Date.parse("2026-10-08T12:00:00Z");
const PARTIAL = {
  tests_run: 43,
  tests_failed: 0,
  tests_passed: true,
  tests_skipped: 66,
  tests_not_run: 66,
};
const MEASURED = [
  "facts.tests_run",
  "facts.tests_failed",
  "facts.tests_passed",
  "facts.tests_not_run",
];

/** The issue's journey: the test step ran 43 tests and 66 skipped for want of a database; the reviewer approved. */
function partialJourney(): WorkItemJourney {
  const journey = journeyInProgress(NOW);
  const steps = journey.steps.map((step) => {
    if (step.transition_id === "t-test" || step.transition_id === "t-review")
      return { ...step, evidence: { facts: PARTIAL, measured: MEASURED } };
    return step;
  });
  return { ...journey, steps };
}

function renderMap(journey: WorkItemJourney) {
  vi.mocked(api.runEvents).mockResolvedValue(runEvents);
  vi.mocked(api.runAccess).mockResolvedValue(runAccess);
  vi.mocked(api.runDiff).mockResolvedValue(runDiff as never);
  vi.mocked(api.decide).mockResolvedValue({});
  return render(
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
}

describe("tests that could not run here (ADR 0312 §1)", () => {
  it("the test step reads partial, not ✓, and says how many could not run", () => {
    renderMap(partialJourney());
    const tester = screen.getByTestId("step-t-test");
    expect(tester).toHaveAccessibleName(/◐ 43 run, 66 not runnable here$/);
    expect(tester).not.toHaveAccessibleName(/✓ 43 tests pass/);
  });

  it("an approving verdict on such a step says the tests it did not run", () => {
    renderMap(partialJourney());
    expect(screen.getByTestId("step-t-review")).toHaveAccessibleName(
      /✓ approved, 66 tests not run here$/,
    );
  });

  it("the step panel's evidence counts them", () => {
    renderMap(partialJourney());
    fireEvent.click(screen.getByTestId("step-t-test"));
    const panel = screen.getByTestId("journey-panel");
    expect(
      within(panel).getByRole("list", { name: "Evidence" }),
    ).toHaveTextContent("◐ 43 run, 0 failed, 66 not runnable here");
  });

  it("a whole run keeps its ✓", () => {
    renderMap(journeyInProgress(NOW));
    expect(screen.getByTestId("step-t-test")).toHaveAccessibleName(
      /✓ 420 tests pass$/,
    );
  });

  it("the evidence panel shows the tests not run, not as a fact of the trade", () => {
    render(<EvidencePanel evidence={{ facts: PARTIAL, measured: MEASURED }} />);
    expect(
      screen.getByText(/◐ 43 run, 66 not runnable here/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Tests not run/i)).toBeNull();
  });

  it.each([
    ["waiting", "◐ 66 tests not run here, waiting for CI"],
    ["green", "✓ CI green, 66 tests not run here"],
    ["red", "✗ CI red, 66 tests not run here"],
  ])("says what the change request's CI answered for them (%s)", (ci, said) => {
    const journey = partialJourney();
    renderMap({
      ...journey,
      steps: journey.steps.map((step) =>
        step.transition_id === "t-test"
          ? { ...step, evidence: { ...step.evidence, unrun_tests_ci: ci } }
          : step,
      ),
    });
    expect(screen.getByTestId("step-t-test")).toHaveAccessibleName(
      new RegExp(`${said}$`),
    );
  });
});

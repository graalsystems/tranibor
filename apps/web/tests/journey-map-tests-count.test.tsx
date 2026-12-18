import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { JourneyMap, saysItsTests } from "@/components/journey/journey-map";
import type { JourneyStep, WorkItemJourney } from "@/lib/types";
import { journeyInProgress } from "@/mocks/journey";

vi.mock("@/lib/session", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/session")>()),
  useSession: () => ({ org: "acme" }),
}));
vi.mock("@/lib/sse", () => ({ useEventStream: () => ({ events: [], connected: false, error: null }) }));

const NOW = Date.parse("2026-10-08T12:00:00Z");

/** The facts the runner measures after every step: the repository's tests ran, whatever the step did. */
function facts(diffFiles: number) {
  return {
    facts: { tests_run: 39, tests_failed: 0, tests_passed: true, diff_files: diffFiles, diff_lines: diffFiles * 10 },
    measured: ["facts.tests_run", "facts.tests_failed", "facts.diff_files", "facts.diff_lines"],
  };
}

/** The in-progress journey, each step's evidence replaced as `evidence` says by transition. */
function journeyWith(evidence: Record<string, JourneyStep["evidence"]>): WorkItemJourney {
  const journey = journeyInProgress(NOW);
  return {
    ...journey,
    steps: journey.steps.map((step) =>
      step.transition_id && step.transition_id in evidence
        ? { ...step, evidence: evidence[step.transition_id] }
        : step,
    ),
  };
}

function renderMap(journey: WorkItemJourney) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <JourneyMap journey={journey} slug="billing-api" itemId={journey.work_item_id} />
    </QueryClientProvider>,
  );
}

describe("a box says how many tests ran only under a step that changed code or tests (#3242)", () => {
  it("triage, specification and plan wrote nothing: their boxes say nothing of the branch's tests", () => {
    renderMap(journeyWith({ "t-triage": facts(0), "t-specify": facts(0), "t-plan": facts(0) }));
    for (const id of ["t-triage", "t-specify", "t-plan"]) {
      expect(screen.getByTestId(`step-${id}`)).not.toHaveAccessibleName(/tests? pass/);
      expect(screen.getByTestId(`step-${id}`)).not.toHaveTextContent(/39 tests/);
    }
  });

  it("a step that changed code says what its tests found", () => {
    renderMap(journeyWith({ "t-implement": facts(4) }));
    expect(screen.getByTestId("step-t-implement")).toHaveAccessibleName(/✓ 39 tests pass$/);
  });

  it("a step whose role is to test says it, even with no diff of its own", () => {
    renderMap(journeyWith({ "t-test": facts(0) }));
    expect(screen.getByTestId("step-t-test")).toHaveAccessibleName(/✓ 39 tests pass$/);
  });

  it("the rule, on its own", () => {
    const evidence = (diff: unknown) => ({ facts: { tests_run: 39, diff_files: diff } });
    expect(saysItsTests("triage", evidence(0))).toBe(false);
    expect(saysItsTests("plan", evidence(undefined))).toBe(false);
    expect(saysItsTests("plan", { facts: { tests_run: 39 } })).toBe(false);
    expect(saysItsTests("implement", evidence(3))).toBe(true);
    expect(saysItsTests("verify", evidence(0))).toBe(true);
    expect(saysItsTests("test", {})).toBe(true);
    expect(saysItsTests(null, evidence(1))).toBe(true);
  });
});

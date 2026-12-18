import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { RunPhases } from "@/components/run-phases";

/**
 * S101-01 (ADR 0326): a run's page and its work item's timeline tell the wait for a runner slot apart
 * from the work. Measured on 2026-12-17: a release-notes step "lasted" 15.6 min for five model calls,
 * because fifteen runs shared three slots.
 */
describe("a run's phases", () => {
  it("say the wait for a slot apart from the work", () => {
    render(
      <RunPhases
        phases={{ waited_s: 720, start_s: 20, work_s: 216, settle_s: 45 }}
      />,
    );
    expect(screen.getByTestId("run-phase-waited").textContent).toBe(
      "waited 12 min for a runner slot",
    );
    expect(screen.getByTestId("run-phase-start").textContent).toContain(
      "started in 20",
    );
    expect(screen.getByTestId("run-phase-work").textContent).toContain(
      "worked 3 min",
    );
    expect(screen.getByTestId("run-phase-settle").textContent).toContain(
      "settled in 45",
    );
  });

  it("say there was no wait when the executor admitted the run at once", () => {
    render(<RunPhases phases={{ waited_s: 0, work_s: 0.4 }} />);
    expect(screen.getByTestId("run-phase-waited").textContent).toBe(
      "no wait for a runner slot",
    );
    expect(screen.getByTestId("run-phase-work").textContent).toContain(
      "under a second",
    );
    expect(screen.queryByTestId("run-phase-settle")).toBeNull();
  });

  it("say nothing for a run measured before the phases were", () => {
    const { container } = render(
      <RunPhases
        phases={{
          waited_s: null,
          start_s: null,
          work_s: null,
          settle_s: null,
        }}
      />,
    );
    expect(container.textContent).toBe("");
    render(<RunPhases phases={null} />);
    expect(screen.queryByTestId("run-phases")).toBeNull();
  });
});

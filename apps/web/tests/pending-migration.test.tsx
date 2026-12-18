import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PendingMigrationNote } from "@/components/ticket/pending-migration";

/**
 * S96-06 (ADR 0308 §6), from a real project on 2026-12-17: a `migrate` sent to a paused work item answered 202
 * and nothing changed until the resume, without a word on the ticket. The ticket now says the move waits.
 */
describe("a change of workflow waiting for the resume", () => {
  it("names the workflow, who asked and that it applies at the resume", () => {
    render(
      <PendingMigrationNote
        pending={{
          workflow: "learning-tache",
          version: 2,
          action: "reroute",
          by: "lead@northwind.dev",
          at: new Date().toISOString(),
        }}
      />,
    );
    const note = screen.getByTestId("pending-migration").textContent ?? "";
    expect(note).toContain("learning-tache v2");
    expect(note).toContain("lead@northwind.dev");
    expect(note).toContain("when it resumes");
  });

  it("says nothing when no change waits", () => {
    const { container } = render(<PendingMigrationNote pending={null} />);
    expect(container.textContent).toBe("");
  });
});

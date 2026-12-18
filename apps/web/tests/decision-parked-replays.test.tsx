import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DecisionBar } from "@/components/decision-bar";
import { api } from "@/lib/api";

/**
 * The abandon step of a work item a failed step parked (LEARNING-53): it said "Approve the move to
 * Abandoned?" and nothing else, after two runs lost to an expired gateway key, and "Send back" brought the
 * same card back. The request now names the step and its failure (`parked`): the card says why the work item
 * waits, and sending it back replays that step, with the person's note if they typed one.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, decide: vi.fn() } };
});

const PARKED = {
  id: "req-1",
  payload: {
    summary: "Approve the move to Abandoned?",
    gives_up: true,
    parked: {
      transition: "t-triage",
      stage: "To start → Triaged",
      reason: "invalid_result",
      run_id: "run-2",
      summary: "the gateway answers the run's key 401: expired_key",
    },
  },
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.decide).mockResolvedValue(undefined as never);
});

describe("the abandon step of a parked work item (LEARNING-53)", () => {
  it("says which step failed and what failed, before offering to abandon", () => {
    render(<DecisionBar itemId="wi-1" kind="approval" request={PARKED} />);
    const why = screen.getByTestId("parked-why");
    expect(why).toHaveTextContent("The step “To start → Triaged” failed");
    expect(why).toHaveTextContent("expired_key");
    const buttons = screen.getAllByRole("button").map((button) => button.textContent);
    expect(buttons[0]).toBe("Replay the step");
    expect(buttons.at(-1)).toBe("Approve, and give up the work item");
  });

  it("replays the step without inventing a reason", async () => {
    render(<DecisionBar itemId="wi-1" kind="approval" request={PARKED} />);
    fireEvent.click(screen.getByRole("button", { name: "Replay the step" }));
    await waitFor(() =>
      expect(api.decide).toHaveBeenCalledWith("wi-1", { request_id: "req-1", kind: "reject" }),
    );
  });

  it("hands the person's note to the replayed step", async () => {
    render(<DecisionBar itemId="wi-1" kind="approval" request={PARKED} />);
    fireEvent.change(screen.getByPlaceholderText("What the agent should know when it starts again"), {
      target: { value: "the queue was blocked, nothing to change" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Replay the step" }));
    await waitFor(() =>
      expect(api.decide).toHaveBeenCalledWith("wi-1", {
        request_id: "req-1",
        kind: "reject",
        reason: "the queue was blocked, nothing to change",
      }),
    );
  });

  it("an abandon step nothing parked is sent back as before", () => {
    render(
      <DecisionBar
        itemId="wi-1"
        kind="approval"
        request={{ payload: { summary: "Approve the move to Abandoned?", gives_up: true } }}
      />,
    );
    expect(screen.queryByTestId("parked-why")).toBeNull();
    expect(screen.getAllByRole("button")[0]).toHaveTextContent("Send back");
  });
});
